"""Deterministic tools, multimodal vision inspector, memory loader, and path guardrails."""

import json
import mimetypes
import os
import re
from pathlib import Path
from typing import Any, Literal, Optional
from urllib.parse import unquote

from google import genai
from google.genai import types
from google.adk.tools.base_tool import BaseTool
from google.adk.tools.tool_context import ToolContext
from pydantic import BaseModel, Field

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SAMPLE_PORTFOLIO_DIR = (PROJECT_ROOT / "sample_portfolio").resolve()
SKILLS_DIR = (PROJECT_ROOT / "skills" / "ux-rubric").resolve()

REQUIRED_CASE_STUDY_SECTIONS: tuple[str, ...] = ("Problem", "Research", "Solution", "Outcome")
ALLOWED_TEXT_EXTENSIONS: set[str] = {".md", ".markdown", ".txt"}
ALLOWED_IMAGE_EXTENSIONS: set[str] = {".png", ".jpg", ".jpeg", ".webp"}
MAX_CASE_STUDY_CHARS = 20_000
MAX_IMAGE_BYTES = 10 * 1024 * 1024  # 10 MB safety cap

PATH_GUARDRAIL_TOOLS: dict[str, tuple[str, set[str]]] = {
    "read_case_study": ("filename", ALLOWED_TEXT_EXTENSIONS),
    "inspect_rendered_ui": ("image_filename", ALLOWED_IMAGE_EXTENSIONS),
}

DEFAULT_DESIGNER_PREFERENCES: dict[str, Any] = {
    "designer_name": "Alex Rivera",
    "target_role": "Senior / Staff Product Designer (Consumer Fintech)",
    "feedback_tone": (
        "Direct, candid, and constructive—prioritize hiring-manager impact and pair "
        "every critique with concrete rewrite examples."
    ),
    "past_critique_notes": [
        "Previously advised to quantify user and business outcomes instead of ending with Next Steps.",
        "Recurring focus area: WCAG 2.2 AA text contrast and non-color status indicators.",
    ],
    "source": "synthetic_seed",
}

_HEADING_PATTERN = re.compile(r"^\s{0,3}#{1,6}\s+(.+?)\s*$", re.MULTILINE)


class VisualIssue(BaseModel):
    """Structured UI critique finding from multimodal inspection."""

    severity: Literal["P0", "P1", "P2"] = Field(description="Priority tier: P0, P1, or P2.")
    category: Literal["layout_hierarchy", "contrast_accessibility", "visual_polish"] = Field(
        description="Critique category."
    )
    finding: str = Field(description="Specific visual issue observed in the screenshot.")
    recommendation: str = Field(description="Concrete, actionable fix.")


class VisualUICritiqueResult(BaseModel):
    """Structured JSON returned by inspect_rendered_ui."""

    image_filename: str = Field(description="Filename inspected inside sample_portfolio/.")
    layout_hierarchy_score: int = Field(ge=1, le=5, description="Layout hierarchy score (1-5).")
    contrast_accessibility_score: int = Field(
        ge=1, le=5, description="Contrast and accessibility score (1-5)."
    )
    visual_polish_score: int = Field(ge=1, le=5, description="Visual polish score (1-5).")
    overall_score: float = Field(ge=1.0, le=5.0, description="Average overall visual score.")
    strengths: list[str] = Field(description="Specific visual strengths observed.")
    issues: list[VisualIssue] = Field(description="Prioritized visual/UX defects.")
    wcag_concerns: list[str] = Field(description="WCAG 2.2 AA concerns identified.")
    summary: str = Field(description="Concise two-sentence executive visual critique.")


def _validate_relative_filename(
    raw_filename: Any,
    allowed_extensions: set[str],
    base_dir: Optional[Path] = None,
) -> tuple[Optional[Path], Optional[str]]:
    """Validate that a filename stays strictly inside sample_portfolio/."""
    target_dir = (base_dir or SAMPLE_PORTFOLIO_DIR).resolve()

    if not isinstance(raw_filename, str) or not raw_filename.strip():
        return None, "Filename must be a non-empty string."

    cleaned = raw_filename.strip()
    decoded = unquote(unquote(cleaned))

    if "\x00" in cleaned or "\x00" in decoded:
        return None, "Null bytes are not permitted in portfolio filenames."

    if "\\" in cleaned or "\\" in decoded:
        return None, "Backslashes are not permitted in portfolio filenames."

    if cleaned.startswith("/") or decoded.startswith("/") or Path(decoded).is_absolute():
        return None, "Absolute paths are blocked; pass a filename inside sample_portfolio/."

    parts = Path(decoded).parts
    if ".." in parts:
        return None, "Path traversal ('..') outside sample_portfolio/ is blocked."

    if any(part.startswith(".") for part in parts if part not in (".",)):
        return None, "Hidden dotfiles are not accessible."

    candidate = (target_dir / decoded).resolve(strict=False)
    if not candidate.is_relative_to(target_dir) or candidate == target_dir:
        return None, "Resolved path escapes sample_portfolio/."

    suffix = candidate.suffix.lower()
    if suffix not in allowed_extensions:
        allowed_str = ", ".join(sorted(allowed_extensions))
        return None, f"Disallowed file extension '{suffix or '<none>'}'. Allowed: {allowed_str}."

    return candidate, None


def validate_portfolio_path_callback(
    tool: BaseTool,
    args: dict[str, Any],
    tool_context: ToolContext,
) -> Optional[dict[str, Any]]:
    """ADK before_tool_callback guardrail blocking path traversal outside sample_portfolio/.

    Returns None to allow execution, or a structured dict to short-circuit and block the tool call.
    """
    tool_name = getattr(tool, "name", "")
    spec = PATH_GUARDRAIL_TOOLS.get(tool_name)
    if spec is None:
        return None

    arg_key, allowed_extensions = spec
    raw_value = args.get(arg_key)
    _, error = _validate_relative_filename(raw_value, allowed_extensions)

    if error is None:
        return None

    # Record a lightweight counter in session state without persisting untrusted external paths.
    try:
        state = getattr(tool_context, "state", None)
        if state is not None:
            state["guardrail:blocked_path_count"] = state.get("guardrail:blocked_path_count", 0) + 1
    except Exception:
        pass

    return {
        "status": "blocked",
        "reason": "path_traversal_guardrail",
        "tool": tool_name,
        "error": error,
    }


def _extract_present_sections(markdown_text: str) -> list[str]:
    """Identify which required case-study sections appear as Markdown headings."""
    headings = [match.group(1).strip().lower() for match in _HEADING_PATTERN.finditer(markdown_text)]
    present: list[str] = []
    for section in REQUIRED_CASE_STUDY_SECTIONS:
        pattern = re.compile(rf"\b{re.escape(section.lower())}\b")
        if any(pattern.search(heading) for heading in headings):
            present.append(section)
    return present


def list_portfolio_projects() -> dict[str, Any]:
    """List synthetic case studies and UI screenshots available in sample_portfolio/."""
    base_dir = SAMPLE_PORTFOLIO_DIR.resolve()
    if not base_dir.exists():
        return {
            "status": "error",
            "error": "sample_portfolio/ directory does not exist.",
            "case_studies": [],
            "screenshots": [],
        }

    case_studies: list[str] = []
    screenshots: list[str] = []

    for entry in sorted(base_dir.rglob("*")):
        if not entry.is_file():
            continue
        rel = entry.relative_to(base_dir)
        if any(part.startswith(".") for part in rel.parts):
            continue
        if not entry.resolve().is_relative_to(base_dir):
            continue
        suffix = entry.suffix.lower()
        rel_str = rel.as_posix()
        if suffix in ALLOWED_TEXT_EXTENSIONS:
            case_studies.append(rel_str)
        elif suffix in ALLOWED_IMAGE_EXTENSIONS:
            screenshots.append(rel_str)

    return {
        "status": "ok",
        "directory": "sample_portfolio/",
        "case_studies": case_studies,
        "screenshots": screenshots,
        "total_files": len(case_studies) + len(screenshots),
    }


def read_case_study(filename: str) -> dict[str, Any]:
    """Read a Markdown case study in sample_portfolio/ and verify required sections.

    Args:
        filename: Relative filename inside sample_portfolio/ (e.g., 'fintech_redesign.md').
    """
    resolved, error = _validate_relative_filename(filename, ALLOWED_TEXT_EXTENSIONS)
    if error is not None or resolved is None:
        return {"status": "error", "error": error or "Invalid filename."}

    if not resolved.exists() or not resolved.is_file():
        available = list_portfolio_projects().get("case_studies", [])
        return {
            "status": "error",
            "error": f"Case study '{filename}' not found in sample_portfolio/.",
            "available_case_studies": available,
        }

    raw_text = resolved.read_text(encoding="utf-8")
    present_sections = _extract_present_sections(raw_text)
    missing_sections = [s for s in REQUIRED_CASE_STUDY_SECTIONS if s not in present_sections]
    word_count = len(raw_text.split())

    truncated = len(raw_text) > MAX_CASE_STUDY_CHARS
    content = raw_text[:MAX_CASE_STUDY_CHARS] if truncated else raw_text

    return {
        "status": "ok",
        "filename": resolved.relative_to(SAMPLE_PORTFOLIO_DIR.resolve()).as_posix(),
        "word_count": word_count,
        "present_sections": present_sections,
        "missing_sections": missing_sections,
        "section_check_passed": len(missing_sections) == 0,
        "truncated": truncated,
        "content": content,
    }


def _load_wcag_reference_snippet() -> str:
    """Load the local WCAG quick checklist to ground multimodal UI inspection."""
    wcag_path = (SKILLS_DIR / "references" / "wcag-checklist.md").resolve()
    if wcag_path.exists() and wcag_path.is_relative_to(SKILLS_DIR):
        return wcag_path.read_text(encoding="utf-8")[:4_000]
    return ""


def inspect_rendered_ui(image_filename: str) -> dict[str, Any]:
    """Inspect a portfolio UI screenshot using Gemini multimodal vision.

    Evaluates layout hierarchy, contrast/accessibility, and visual polish on a 1-5 scale
    and returns structured JSON matching VisualUICritiqueResult.

    Args:
        image_filename: Relative image filename inside sample_portfolio/ (.png, .jpg, .webp).
    """
    resolved, error = _validate_relative_filename(image_filename, ALLOWED_IMAGE_EXTENSIONS)
    if error is not None or resolved is None:
        return {"status": "error", "error": error or "Invalid image filename."}

    if not resolved.exists() or not resolved.is_file():
        available = list_portfolio_projects().get("screenshots", [])
        return {
            "status": "error",
            "error": (
                f"Screenshot '{image_filename}' was not found in sample_portfolio/. "
                "Do not fabricate visual observations; evaluate only text-described UI details."
            ),
            "available_screenshots": available,
        }

    file_size = resolved.stat().st_size
    if file_size > MAX_IMAGE_BYTES:
        return {
            "status": "error",
            "error": f"Image exceeds maximum allowed size ({MAX_IMAGE_BYTES} bytes).",
        }

    api_key = os.getenv("GOOGLE_API_KEY") or os.getenv("GEMINI_API_KEY")
    if not api_key:
        return {
            "status": "error",
            "error": (
                "Missing GOOGLE_API_KEY (or GEMINI_API_KEY) environment variable "
                "for Gemini multimodal inspection."
            ),
        }

    mime_type, _ = mimetypes.guess_type(resolved.name)
    mime_type = mime_type or "image/png"
    image_bytes = resolved.read_bytes()
    wcag_snippet = _load_wcag_reference_snippet()
    model_name = os.getenv("PORTFOLIO_MODEL", "gemini-2.5-flash")

    prompt = (
        "You are a Staff UX/UI Design Critic evaluating a synthetic portfolio UI screenshot.\n"
        f"Image filename: {resolved.name}\n"
        "Score layout hierarchy, contrast/accessibility, and visual polish from 1 to 5.\n"
        "Ground accessibility checks in this WCAG 2.2 AA checklist:\n"
        f"{wcag_snippet}\n\n"
        "Return concise, evidence-based JSON strictly following the provided schema."
    )

    try:
        client = genai.Client(api_key=api_key)
        response = client.models.generate_content(
            model=model_name,
            contents=[
                types.Part.from_bytes(data=image_bytes, mime_type=mime_type),
                prompt,
            ],
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                response_schema=VisualUICritiqueResult,
                temperature=0.2,
            ),
        )
        raw_json = response.text or ""
        parsed = VisualUICritiqueResult.model_validate(json.loads(raw_json))
        return {"status": "ok", **parsed.model_dump()}
    except Exception as exc:
        return {
            "status": "error",
            "error": f"Gemini multimodal UI inspection failed: {type(exc).__name__}.",
        }


def load_ux_rubric(topic: str = "all") -> dict[str, Any]:
    """Load on-demand UX critique rubric and/or WCAG checklist from skills/ux-rubric/.

    Args:
        topic: One of 'rubric', 'wcag', or 'all'.
    """
    normalized = topic.strip().lower()
    allowed_topics = {"rubric", "wcag", "all"}
    if normalized not in allowed_topics:
        return {
            "status": "error",
            "error": f"Invalid topic '{topic}'. Choose from: rubric, wcag, all.",
        }

    result: dict[str, Any] = {"status": "ok", "topic": normalized}
    if normalized in ("rubric", "all"):
        rubric_path = (SKILLS_DIR / "SKILL.md").resolve()
        result["rubric"] = rubric_path.read_text(encoding="utf-8") if rubric_path.exists() else ""
    if normalized in ("wcag", "all"):
        wcag_path = (SKILLS_DIR / "references" / "wcag-checklist.md").resolve()
        result["wcag_checklist"] = (
            wcag_path.read_text(encoding="utf-8") if wcag_path.exists() else ""
        )
    return result


async def load_designer_preferences(query: str, tool_context: ToolContext) -> dict[str, Any]:
    """Search persistent ADK memory for the designer's target role, tone, and past notes.

    Args:
        query: Natural-language search query (e.g., 'target role feedback tone past critique').
        tool_context: ADK ToolContext providing memory search and scoped state access.
    """
    memory_hits: list[str] = []
    source = "synthetic_seed"

    try:
        search_response = await tool_context.search_memory(query)
        for entry in getattr(search_response, "memories", []) or []:
            content = getattr(entry, "content", None)
            parts = getattr(content, "parts", None) or []
            for part in parts:
                text = getattr(part, "text", None)
                if text:
                    memory_hits.append(text.strip())
        if memory_hits:
            source = "adk_memory_service"
    except (ValueError, NotImplementedError, AttributeError):
        # MemoryService may not be attached in minimal CLI/unit-test runs.
        memory_hits = []

    state = getattr(tool_context, "state", None) or {}
    target_role = state.get("user:target_role") or DEFAULT_DESIGNER_PREFERENCES["target_role"]
    feedback_tone = state.get("user:feedback_tone") or DEFAULT_DESIGNER_PREFERENCES["feedback_tone"]
    past_notes = (
        state.get("user:past_critique_notes") or DEFAULT_DESIGNER_PREFERENCES["past_critique_notes"]
    )

    if memory_hits:
        return {
            "status": "ok",
            "source": source,
            "query": query,
            "target_role": target_role,
            "feedback_tone": feedback_tone,
            "past_critique_notes": past_notes,
            "memory_hits": memory_hits[:5],
        }

    return {
        "status": "ok",
        "source": source,
        "query": query,
        **DEFAULT_DESIGNER_PREFERENCES,
        "memory_hits": [],
    }
