"""Unit tests for deterministic portfolio tools, path-traversal guardrails, and OTel plugin."""

import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from portfolio_critic import agent as agent_module
from portfolio_critic import tools


def _make_tool(name: str) -> SimpleNamespace:
    return SimpleNamespace(name=name)


def _make_tool_context(
    *,
    state: dict | None = None,
    memories: list[str] | None = None,
    raise_memory_error: bool = False,
) -> SimpleNamespace:
    async def _search_memory(query: str) -> SimpleNamespace:
        if raise_memory_error:
            raise ValueError("MemoryService not configured.")
        entries = [
            SimpleNamespace(content=SimpleNamespace(parts=[SimpleNamespace(text=m)]))
            for m in (memories or [])
        ]
        return SimpleNamespace(memories=entries)

    return SimpleNamespace(
        state=state if state is not None else {},
        invocation_id="inv-test-001",
        agent_name="portfolio_critic_coordinator",
        search_memory=AsyncMock(side_effect=_search_memory),
    )


def test_list_portfolio_projects_returns_synthetic_case_study() -> None:
    result = tools.list_portfolio_projects()
    assert result["status"] == "ok"
    assert "fintech_redesign.md" in result["case_studies"]
    assert result["total_files"] >= 1


def test_read_case_study_detects_missing_outcome_section() -> None:
    result = tools.read_case_study("fintech_redesign.md")
    assert result["status"] == "ok"
    assert result["filename"] == "fintech_redesign.md"
    assert set(result["present_sections"]) == {"Problem", "Research", "Solution"}
    assert result["missing_sections"] == ["Outcome"]
    assert result["section_check_passed"] is False
    assert result["word_count"] > 100
    assert "#B5B5B5" in result["content"]


def test_read_case_study_missing_file_returns_error() -> None:
    result = tools.read_case_study("does_not_exist.md")
    assert result["status"] == "error"
    assert "fintech_redesign.md" in result["available_case_studies"]


@pytest.mark.parametrize(
    ("tool_name", "arg_key", "valid_name"),
    [
        ("read_case_study", "filename", "fintech_redesign.md"),
        ("inspect_rendered_ui", "image_filename", "fintech_dashboard.png"),
        ("inspect_rendered_ui", "image_filename", "screens/mobile_home.webp"),
    ],
)
def test_validate_portfolio_path_callback_allows_safe_paths(
    tool_name: str,
    arg_key: str,
    valid_name: str,
) -> None:
    ctx = _make_tool_context()
    outcome = tools.validate_portfolio_path_callback(
        tool=_make_tool(tool_name),
        args={arg_key: valid_name},
        tool_context=ctx,
    )
    assert outcome is None


@pytest.mark.parametrize(
    ("tool_name", "arg_key", "malicious_input"),
    [
        ("read_case_study", "filename", "../pyproject.toml"),
        ("read_case_study", "filename", "../../etc/passwd"),
        ("read_case_study", "filename", "/etc/passwd"),
        ("read_case_study", "filename", "..\\secret.md"),
        ("read_case_study", "filename", "%2e%2e/README.md"),
        ("read_case_study", "filename", "%252e%252e/AGENTS.md"),
        ("read_case_study", "filename", "fintech_redesign.md\x00.txt"),
        ("read_case_study", "filename", ".env"),
        ("read_case_study", "filename", "exploit.py"),
        ("inspect_rendered_ui", "image_filename", "../README.md"),
        ("inspect_rendered_ui", "image_filename", "fintech_redesign.md"),
    ],
)
def test_validate_portfolio_path_callback_blocks_traversal_and_bad_extensions(
    tool_name: str,
    arg_key: str,
    malicious_input: str,
) -> None:
    ctx = _make_tool_context()
    outcome = tools.validate_portfolio_path_callback(
        tool=_make_tool(tool_name),
        args={arg_key: malicious_input},
        tool_context=ctx,
    )
    assert outcome is not None
    assert outcome["status"] == "blocked"
    assert outcome["reason"] == "path_traversal_guardrail"
    assert ctx.state["guardrail:blocked_path_count"] == 1


def test_validate_portfolio_path_callback_blocks_symlink_escape(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    portfolio_dir = tmp_path / "sample_portfolio"
    portfolio_dir.mkdir()
    secret_file = tmp_path / "outside_secret.md"
    secret_file.write_text("TOP SECRET", encoding="utf-8")

    link = portfolio_dir / "sneaky.md"
    link.symlink_to(secret_file)

    monkeypatch.setattr(tools, "SAMPLE_PORTFOLIO_DIR", portfolio_dir.resolve())
    ctx = _make_tool_context()
    outcome = tools.validate_portfolio_path_callback(
        tool=_make_tool("read_case_study"),
        args={"filename": "sneaky.md"},
        tool_context=ctx,
    )
    assert outcome is not None
    assert outcome["status"] == "blocked"


def test_inspect_rendered_ui_handles_missing_image() -> None:
    result = tools.inspect_rendered_ui("missing_mock.png")
    assert result["status"] == "error"
    assert "not found" in result["error"].lower()


def test_inspect_rendered_ui_returns_structured_json_with_mocked_gemini(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    portfolio_dir = tmp_path / "sample_portfolio"
    portfolio_dir.mkdir()
    fake_png = portfolio_dir / "fintech_dashboard.png"
    fake_png.write_bytes(b"\x89PNG\r\n\x1a\nfake-bytes")

    monkeypatch.setattr(tools, "SAMPLE_PORTFOLIO_DIR", portfolio_dir.resolve())
    monkeypatch.setenv("GOOGLE_API_KEY", "synthetic-test-key")

    expected_payload = {
        "image_filename": "fintech_dashboard.png",
        "layout_hierarchy_score": 3,
        "contrast_accessibility_score": 2,
        "visual_polish_score": 4,
        "overall_score": 3.0,
        "strengths": ["Consistent card padding and whitespace."],
        "issues": [
            {
                "severity": "P0",
                "category": "contrast_accessibility",
                "finding": "Muted gray metadata fails 4.5:1 contrast.",
                "recommendation": "Darken secondary text from #B5B5B5 to #595959.",
            }
        ],
        "wcag_concerns": ["WCAG 1.4.3 normal text contrast below 4.5:1."],
        "summary": "Clean visual rhythm undermined by low contrast and color-only status cues.",
    }

    mock_response = SimpleNamespace(text=json.dumps(expected_payload))
    mock_client = MagicMock()
    mock_client.models.generate_content.return_value = mock_response

    with patch("portfolio_critic.tools.genai.Client", return_value=mock_client):
        result = tools.inspect_rendered_ui("fintech_dashboard.png")

    assert result["status"] == "ok"
    assert result["contrast_accessibility_score"] == 2
    assert result["issues"][0]["severity"] == "P0"


@pytest.mark.asyncio
async def test_load_designer_preferences_returns_memory_hits() -> None:
    ctx = _make_tool_context(
        state={"user:target_role": "Staff Product Designer"},
        memories=["Prefers candid critique focused on measurable fintech outcomes."],
    )
    result = await tools.load_designer_preferences("target role and tone", ctx)
    assert result["status"] == "ok"
    assert result["source"] == "adk_memory_service"
    assert result["target_role"] == "Staff Product Designer"
    assert len(result["memory_hits"]) == 1


@pytest.mark.asyncio
async def test_load_designer_preferences_falls_back_when_memory_unavailable() -> None:
    ctx = _make_tool_context(raise_memory_error=True)
    result = await tools.load_designer_preferences("preferences", ctx)
    assert result["status"] == "ok"
    assert result["source"] == "synthetic_seed"
    assert "Senior / Staff Product Designer" in result["target_role"]


def test_load_ux_rubric_loads_markdown_and_rejects_invalid_topic() -> None:
    ok_res = tools.load_ux_rubric("all")
    assert ok_res["status"] == "ok"
    assert "Problem Framing" in ok_res["rubric"]
    assert "4.5:1" in ok_res["wcag_checklist"]

    err_res = tools.load_ux_rubric("../secret")
    assert err_res["status"] == "error"


@pytest.mark.asyncio
async def test_otel_tracing_plugin_emits_nested_session_think_tool_spans() -> None:
    exporter = InMemorySpanExporter()
    tracer = agent_module.configure_tracing(exporter=exporter)
    plugin = agent_module.OtelTracingPlugin(tracer=tracer)

    inv_ctx = SimpleNamespace(
        invocation_id="inv-trace-1",
        app_name="portfolio_critic",
        user_id="alex_rivera",
        agent=SimpleNamespace(name="portfolio_critic_coordinator"),
        session=SimpleNamespace(id="sess-1"),
    )
    cb_ctx = SimpleNamespace(
        invocation_id="inv-trace-1",
        agent_name="portfolio_critic_coordinator",
    )
    tool_ctx = SimpleNamespace(
        invocation_id="inv-trace-1",
        agent_name="portfolio_critic_coordinator",
    )

    await plugin.before_run_callback(invocation_context=inv_ctx)
    await plugin.before_model_callback(
        callback_context=cb_ctx,
        llm_request=SimpleNamespace(model="gemini-2.5-flash", contents=["review"]),
    )
    await plugin.after_model_callback(
        callback_context=cb_ctx,
        llm_response=SimpleNamespace(
            usage_metadata=SimpleNamespace(prompt_token_count=120, candidates_token_count=45)
        ),
    )
    await plugin.before_tool_callback(
        tool=_make_tool("read_case_study"),
        tool_args={"filename": "fintech_redesign.md"},
        tool_context=tool_ctx,
    )
    await plugin.after_tool_callback(
        tool=_make_tool("read_case_study"),
        tool_args={"filename": "fintech_redesign.md"},
        tool_context=tool_ctx,
        result={"status": "ok"},
    )
    await plugin.after_run_callback(invocation_context=inv_ctx)

    spans = exporter.get_finished_spans()
    names = [s.name for s in spans]
    assert "agent.session" in names
    assert "agent.think" in names
    assert "agent.tool" in names

    session_span = next(s for s in spans if s.name == "agent.session")
    think_span = next(s for s in spans if s.name == "agent.think")
    tool_span = next(s for s in spans if s.name == "agent.tool")

    assert think_span.parent is not None
    assert think_span.parent.span_id == session_span.context.span_id
    assert tool_span.parent is not None
    assert tool_span.parent.span_id == session_span.context.span_id
    assert think_span.attributes["gen_ai.usage.input_tokens"] == 120
