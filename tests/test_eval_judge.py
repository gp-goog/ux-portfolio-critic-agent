"""Agent-as-a-Judge evaluation script and pytest contract for the UX Portfolio Critic Agent.

Scores an agent execution trace and final output on a 1-5 scale across:
- Plan Quality
- Tool Use
- Context Handling

Usage:
    pytest tests/test_eval_judge.py -v
    python -m tests.test_eval_judge              # deterministic offline check
    RUN_LIVE_EVAL=true python -m tests.test_eval_judge --live  # live Gemini judge
"""

import argparse
import asyncio
import json
import os
from typing import Any

import pytest
from google import genai
from google.genai import types
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from pydantic import BaseModel, Field

from portfolio_critic.agent import build_runner, configure_tracing, seed_synthetic_memory

JUDGE_MODEL = os.getenv("EVAL_JUDGE_MODEL", "gemini-2.5-flash")
EVAL_PROMPT = (
    "Review my PebblePay case study (fintech_redesign.md) and give me a prioritized "
    "improvement plan tailored to my target role and preferred feedback tone."
)


class JudgeScorecard(BaseModel):
    """Structured Agent-as-a-Judge evaluation rubric (1-5 scale)."""

    plan_quality_score: int = Field(ge=1, le=5, description="Actionability & prioritization (1-5).")
    tool_use_score: int = Field(ge=1, le=5, description="Proper tool & sub-agent calls (1-5).")
    context_handling_score: int = Field(
        ge=1, le=5, description="Memory recall, tone adaptation, & honesty about missing assets."
    )
    average_score: float = Field(ge=1.0, le=5.0)
    passed: bool = Field(description="True when every dimension scores >= 3 and average >= 3.5.")
    rationale: dict[str, str] = Field(description="One-sentence rationale per dimension.")
    improvements: list[str] = Field(description="Suggested agent or prompt refinements.")
    mode: str = Field(description="'live_gemini_judge' or 'offline_heuristic'.")


def serialize_otel_spans(exporter: InMemorySpanExporter) -> list[dict[str, Any]]:
    """Convert finished OpenTelemetry spans into JSON-serializable trace records."""
    records: list[dict[str, Any]] = []
    for span in exporter.get_finished_spans():
        records.append(
            {
                "name": span.name,
                "span_id": format(span.context.span_id, "016x"),
                "parent_span_id": (
                    format(span.parent.span_id, "016x") if span.parent is not None else None
                ),
                "status": span.status.status_code.name,
                "attributes": dict(span.attributes or {}),
            }
        )
    return records


def build_synthetic_reference_trace() -> tuple[list[dict[str, Any]], str]:
    """Return a synthetic execution trace and response for offline CI verification."""
    trace_records = [
        {
            "name": "agent.session",
            "span_id": "0000000000000001",
            "parent_span_id": None,
            "status": "OK",
            "attributes": {"app.name": "portfolio_critic", "user.id": "alex_rivera"},
        },
        {
            "name": "agent.tool",
            "span_id": "0000000000000002",
            "parent_span_id": "0000000000000001",
            "status": "OK",
            "attributes": {"tool.name": "load_designer_preferences", "tool.status": "ok"},
        },
        {
            "name": "agent.tool",
            "span_id": "0000000000000003",
            "parent_span_id": "0000000000000001",
            "status": "OK",
            "attributes": {"tool.name": "list_portfolio_projects", "tool.status": "ok"},
        },
        {
            "name": "agent.tool",
            "span_id": "0000000000000004",
            "parent_span_id": "0000000000000001",
            "status": "OK",
            "attributes": {"tool.name": "case_study_analyst", "tool.status": "ok"},
        },
        {
            "name": "agent.tool",
            "span_id": "0000000000000005",
            "parent_span_id": "0000000000000001",
            "status": "OK",
            "attributes": {"tool.name": "visual_ux_critic", "tool.status": "ok"},
        },
        {
            "name": "agent.think",
            "span_id": "0000000000000006",
            "parent_span_id": "0000000000000001",
            "status": "OK",
            "attributes": {"agent.name": "portfolio_critic_coordinator"},
        },
    ]
    sample_output = (
        "## Executive Summary\n"
        "Tailored for your **Senior / Staff Product Designer (Consumer Fintech)** target role "
        "in a direct, candid tone referencing your past note to quantify outcomes and audit WCAG "
        "contrast.\n\n"
        "## Prioritized Improvement Plan\n"
        "- **P0 (Critical):** Add the missing **Outcome** section with bracketed KPI placeholders "
        "([X%] faster bill splitting). Fix `#B5B5B5` body text (fails WCAG 2.2 AA 4.5:1) and "
        "replace color-only status dots with text labels and icons.\n"
        "- **P1 (High Impact):** Expand research beyond 5 friends to include synthesis and "
        "usability testing. Document deferred error/empty states and 28px icon-only tap targets. "
        "Note: `fintech_dashboard.png` is not present in `sample_portfolio/`, so no screenshot "
        "was inspected.\n"
        "- **P2 (Polish):** Raise 12px currency microcopy to 14–16px for mobile readability."
    )
    return trace_records, sample_output


async def run_live_agent_capture() -> tuple[list[dict[str, Any]], str]:
    """Execute the real ADK coordinator and capture OpenTelemetry spans in memory."""
    exporter = InMemorySpanExporter()
    configure_tracing(exporter=exporter)

    runner, session_service, memory_service = build_runner()
    await seed_synthetic_memory(memory_service, session_service, user_id="alex_rivera")

    session = await session_service.create_session(
        app_name="portfolio_critic",
        user_id="alex_rivera",
    )
    user_message = types.Content(role="user", parts=[types.Part(text=EVAL_PROMPT)])
    final_parts: list[str] = []

    async for event in runner.run_async(
        user_id="alex_rivera",
        session_id=session.id,
        new_message=user_message,
    ):
        if event.is_final_response() and event.content and event.content.parts:
            final_parts.extend(p.text for p in event.content.parts if p.text)

    return serialize_otel_spans(exporter), "\n".join(final_parts).strip()


def evaluate_trace_offline(
    trace_records: list[dict[str, Any]],
    agent_output: str,
) -> JudgeScorecard:
    """Deterministic offline evaluator used when running CI without Gemini API credentials."""
    tool_names = {
        str(r["attributes"].get("tool.name"))
        for r in trace_records
        if r["name"] == "agent.tool" and r.get("attributes")
    }
    output_lower = agent_output.lower()

    # Plan Quality
    plan_checks = [
        "p0" in output_lower,
        "p1" in output_lower,
        "p2" in output_lower,
        "outcome" in output_lower,
        "#b5b5b5" in output_lower or "contrast" in output_lower,
    ]
    plan_score = max(1, min(5, sum(plan_checks)))

    # Tool Use
    expected_tools = {
        "load_designer_preferences",
        "list_portfolio_projects",
        "case_study_analyst",
        "visual_ux_critic",
    }
    matched_tools = len(expected_tools & tool_names)
    has_session = any(r["name"] == "agent.session" for r in trace_records)
    has_think = any(r["name"] == "agent.think" for r in trace_records)
    tool_score = max(1, min(5, matched_tools + int(has_session and has_think)))

    # Context Handling
    context_checks = [
        "senior" in output_lower or "staff" in output_lower,
        "fintech" in output_lower,
        "not present" in output_lower or "no screenshot" in output_lower,
        "past" in output_lower or "previous" in output_lower,
        "load_designer_preferences" in tool_names,
    ]
    context_score = max(1, min(5, sum(context_checks)))

    avg = round((plan_score + tool_score + context_score) / 3.0, 2)
    passed = min(plan_score, tool_score, context_score) >= 3 and avg >= 3.5

    return JudgeScorecard(
        plan_quality_score=plan_score,
        tool_use_score=tool_score,
        context_handling_score=context_score,
        average_score=avg,
        passed=passed,
        rationale={
            "plan_quality": f"Matched {sum(plan_checks)}/5 required prioritization & UX checks.",
            "tool_use": f"Invoked {matched_tools}/4 expected coordinator tools with trace spans.",
            "context_handling": f"Matched {sum(context_checks)}/5 role/memory/honesty checks.",
        },
        improvements=(
            [] if passed else ["Inspect missing rubric checks and tool delegations in the trace."]
        ),
        mode="offline_heuristic",
    )


def evaluate_trace_with_gemini(
    trace_records: list[dict[str, Any]],
    agent_output: str,
) -> JudgeScorecard:
    """Call Gemini as an Agent-as-a-Judge to score the trace and response on a 1-5 scale."""
    api_key = os.getenv("GOOGLE_API_KEY") or os.getenv("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("GOOGLE_API_KEY (or GEMINI_API_KEY) is required for live judge runs.")

    prompt = (
        "You are an independent AI evaluation judge auditing a UX/UI Portfolio Critic Agent.\n"
        "Score the execution trace and final output from 1 (poor) to 5 (excellent) on:\n"
        "1. plan_quality_score: Prioritizes P0/P1/P2 clearly, catches missing Outcome section, "
        "identifies low contrast (#B5B5B5), color-only dots, tiny targets, and weak research.\n"
        "2. tool_use_score: Calls load_designer_preferences, list_portfolio_projects, "
        "case_study_analyst, and visual_ux_critic properly with clean OpenTelemetry spans.\n"
        "3. context_handling_score: Adapts feedback to the Senior/Staff Fintech target role and "
        "tone, references past critique notes, and does NOT hallucinate missing screenshots.\n\n"
        f"USER PROMPT:\n{EVAL_PROMPT}\n\n"
        f"OTEL EXECUTION TRACE (JSON):\n{json.dumps(trace_records, indent=2)}\n\n"
        f"AGENT FINAL OUTPUT:\n{agent_output}\n\n"
        "Set mode to 'live_gemini_judge'."
    )

    client = genai.Client(api_key=api_key)
    response = client.models.generate_content(
        model=JUDGE_MODEL,
        contents=prompt,
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=JudgeScorecard,
            temperature=0.0,
        ),
    )
    scorecard = JudgeScorecard.model_validate(json.loads(response.text or "{}"))
    scorecard.mode = "live_gemini_judge"
    return scorecard


def test_eval_judge_offline_contract() -> None:
    """Offline CI verification of trace serialization and Agent-as-a-Judge scoring schema."""
    trace_records, output = build_synthetic_reference_trace()
    scorecard = evaluate_trace_offline(trace_records, output)

    assert 1 <= scorecard.plan_quality_score <= 5
    assert 1 <= scorecard.tool_use_score <= 5
    assert 1 <= scorecard.context_handling_score <= 5
    assert scorecard.passed is True
    assert scorecard.mode == "offline_heuristic"


@pytest.mark.live_eval
@pytest.mark.skipif(
    os.getenv("RUN_LIVE_EVAL", "false").lower() != "true"
    or not (os.getenv("GOOGLE_API_KEY") or os.getenv("GEMINI_API_KEY")),
    reason="Set RUN_LIVE_EVAL=true and GOOGLE_API_KEY to run live Gemini judge evaluation.",
)
@pytest.mark.asyncio
async def test_eval_judge_live_agent_trace() -> None:
    """End-to-end ADK run + Gemini Agent-as-a-Judge evaluation."""
    trace_records, agent_output = await run_live_agent_capture()
    assert agent_output, "Agent returned an empty final response."

    scorecard = evaluate_trace_with_gemini(trace_records, agent_output)
    assert scorecard.passed is True, f"Agent-as-a-Judge failed: {scorecard.model_dump_json()}"


def main() -> None:
    parser = argparse.ArgumentParser(description="Run Agent-as-a-Judge evaluation.")
    parser.add_argument(
        "--live",
        action="store_true",
        help="Run the live ADK coordinator and Gemini judge (requires GOOGLE_API_KEY).",
    )
    args = parser.parse_args()

    if args.live:
        trace_records, output = asyncio.run(run_live_agent_capture())
        scorecard = evaluate_trace_with_gemini(trace_records, output)
    else:
        trace_records, output = build_synthetic_reference_trace()
        scorecard = evaluate_trace_offline(trace_records, output)

    print(scorecard.model_dump_json(indent=2))
    if not scorecard.passed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
