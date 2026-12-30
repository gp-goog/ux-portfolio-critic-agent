"""Google ADK multi-agent coordinator, ContextFilterPlugin, and OpenTelemetry tracing."""

import os
from typing import Any, Optional

from google.adk.agents import LlmAgent
from google.adk.agents.callback_context import CallbackContext
from google.adk.apps import App
from google.adk.events import Event
from google.adk.memory import InMemoryMemoryService
from google.adk.models.llm_request import LlmRequest
from google.adk.models.llm_response import LlmResponse
from google.adk.plugins import ContextFilterPlugin
from google.adk.plugins.base_plugin import BasePlugin
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.adk.tools.agent_tool import AgentTool
from google.adk.tools.base_tool import BaseTool
from google.adk.tools.tool_context import ToolContext
from google.genai import types
from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import (
    BatchSpanProcessor,
    ConsoleSpanExporter,
    SimpleSpanProcessor,
    SpanExporter,
)
from opentelemetry.trace import Span, Status, StatusCode

from portfolio_critic.tools import (
    inspect_rendered_ui,
    list_portfolio_projects,
    load_designer_preferences,
    load_ux_rubric,
    read_case_study,
    validate_portfolio_path_callback,
)

MODEL_NAME = os.getenv("PORTFOLIO_MODEL", "gemini-2.5-flash")
SERVICE_NAME = os.getenv("OTEL_SERVICE_NAME", "ux-portfolio-critic-agent")

_TRACER_PROVIDER_CONFIGURED = False


def configure_tracing(exporter: Optional[SpanExporter] = None) -> trace.Tracer:
    """Configure OpenTelemetry tracing once for console, OTLP, or custom test exporters."""
    global _TRACER_PROVIDER_CONFIGURED

    current_provider = trace.get_tracer_provider()
    if exporter is not None:
        # Allow tests/eval harnesses to attach an InMemorySpanExporter without clobbering globals.
        if isinstance(current_provider, TracerProvider):
            current_provider.add_span_processor(SimpleSpanProcessor(exporter))
            _TRACER_PROVIDER_CONFIGURED = True
        else:
            provider = TracerProvider(resource=Resource.create({"service.name": SERVICE_NAME}))
            provider.add_span_processor(SimpleSpanProcessor(exporter))
            trace.set_tracer_provider(provider)
            _TRACER_PROVIDER_CONFIGURED = True
        return trace.get_tracer(SERVICE_NAME)

    if _TRACER_PROVIDER_CONFIGURED:
        return trace.get_tracer(SERVICE_NAME)

    provider = TracerProvider(resource=Resource.create({"service.name": SERVICE_NAME}))

    otlp_endpoint = os.getenv("OTEL_EXPORTER_OTLP_TRACES_ENDPOINT")
    if otlp_endpoint:
        provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=otlp_endpoint)))

    console_enabled = os.getenv("OTEL_CONSOLE_EXPORT", "false").lower() == "true"
    if console_enabled:
        provider.add_span_processor(SimpleSpanProcessor(ConsoleSpanExporter()))

    trace.set_tracer_provider(provider)
    _TRACER_PROVIDER_CONFIGURED = True
    return trace.get_tracer(SERVICE_NAME)


def _sanitize_tool_args(tool_args: dict[str, Any]) -> str:
    """Serialize non-sensitive tool argument metadata for span attributes."""
    safe_summary: dict[str, str] = {}
    for key, value in (tool_args or {}).items():
        if any(token in key.lower() for token in ("key", "token", "secret", "password")):
            safe_summary[key] = "[REDACTED]"
        else:
            safe_summary[key] = str(value)[:120]
    return str(safe_summary)


class OtelTracingPlugin(BasePlugin):
    """Global ADK plugin emitting agent.session, agent.think, and agent.tool spans."""

    def __init__(self, tracer: Optional[trace.Tracer] = None) -> None:
        super().__init__(name="otel_tracing_plugin")
        self._tracer = tracer or trace.get_tracer(SERVICE_NAME)
        self._session_spans: dict[str, Span] = {}
        self._think_stacks: dict[str, list[Span]] = {}
        self._tool_stacks: dict[str, list[Span]] = {}

    def _parent_context_for_invocation(self, invocation_id: str) -> Any:
        session_span = self._session_spans.get(invocation_id)
        if session_span is not None:
            return trace.set_span_in_context(session_span)
        return None

    async def before_run_callback(self, *, invocation_context: Any) -> Optional[types.Content]:
        invocation_id = getattr(invocation_context, "invocation_id", "unknown")
        session = getattr(invocation_context, "session", None)
        agent = getattr(invocation_context, "agent", None)

        span = self._tracer.start_span(
            "agent.session",
            attributes={
                "app.name": str(getattr(invocation_context, "app_name", "portfolio_critic")),
                "agent.name": str(getattr(agent, "name", "unknown")),
                "invocation.id": str(invocation_id),
                "session.id": str(getattr(session, "id", "unknown")),
                "user.id": str(getattr(invocation_context, "user_id", "anonymous")),
            },
        )
        self._session_spans[invocation_id] = span
        return None

    async def after_run_callback(self, *, invocation_context: Any) -> None:
        invocation_id = getattr(invocation_context, "invocation_id", "unknown")
        span = self._session_spans.pop(invocation_id, None)
        if span is not None and span.is_recording():
            span.set_status(Status(StatusCode.OK))
            span.end()

    async def before_model_callback(
        self,
        *,
        callback_context: CallbackContext,
        llm_request: LlmRequest,
    ) -> Optional[LlmResponse]:
        invocation_id = getattr(callback_context, "invocation_id", "unknown")
        agent_name = getattr(callback_context, "agent_name", "unknown")
        key = f"{invocation_id}:{agent_name}"

        contents = getattr(llm_request, "contents", None) or []
        span = self._tracer.start_span(
            "agent.think",
            context=self._parent_context_for_invocation(invocation_id),
            attributes={
                "agent.name": str(agent_name),
                "gen_ai.request.model": str(getattr(llm_request, "model", MODEL_NAME) or MODEL_NAME),
                "agent.content_count": len(contents),
            },
        )
        self._think_stacks.setdefault(key, []).append(span)
        return None

    async def after_model_callback(
        self,
        *,
        callback_context: CallbackContext,
        llm_response: LlmResponse,
    ) -> Optional[LlmResponse]:
        invocation_id = getattr(callback_context, "invocation_id", "unknown")
        agent_name = getattr(callback_context, "agent_name", "unknown")
        key = f"{invocation_id}:{agent_name}"

        stack = self._think_stacks.get(key, [])
        if stack:
            span = stack.pop()
            usage = getattr(llm_response, "usage_metadata", None)
            if usage is not None:
                prompt_tokens = getattr(usage, "prompt_token_count", None)
                output_tokens = getattr(usage, "candidates_token_count", None)
                if prompt_tokens is not None:
                    span.set_attribute("gen_ai.usage.input_tokens", int(prompt_tokens))
                if output_tokens is not None:
                    span.set_attribute("gen_ai.usage.output_tokens", int(output_tokens))
            if span.is_recording():
                span.set_status(Status(StatusCode.OK))
                span.end()
        return None

    async def on_model_error_callback(
        self,
        *,
        callback_context: CallbackContext,
        llm_request: LlmRequest,
        error: Exception,
    ) -> Optional[LlmResponse]:
        invocation_id = getattr(callback_context, "invocation_id", "unknown")
        agent_name = getattr(callback_context, "agent_name", "unknown")
        key = f"{invocation_id}:{agent_name}"

        stack = self._think_stacks.get(key, [])
        if stack:
            span = stack.pop()
            span.record_exception(error)
            span.set_status(Status(StatusCode.ERROR, str(error)))
            if span.is_recording():
                span.end()
        return None

    async def before_tool_callback(
        self,
        *,
        tool: BaseTool,
        tool_args: dict[str, Any],
        tool_context: ToolContext,
    ) -> Optional[dict[str, Any]]:
        invocation_id = getattr(tool_context, "invocation_id", "unknown")
        agent_name = getattr(tool_context, "agent_name", "unknown")
        tool_name = getattr(tool, "name", "unknown")
        key = f"{invocation_id}:{agent_name}:{tool_name}"

        span = self._tracer.start_span(
            "agent.tool",
            context=self._parent_context_for_invocation(invocation_id),
            attributes={
                "agent.name": str(agent_name),
                "tool.name": str(tool_name),
                "tool.args": _sanitize_tool_args(tool_args),
            },
        )
        self._tool_stacks.setdefault(key, []).append(span)
        return None

    async def after_tool_callback(
        self,
        *,
        tool: BaseTool,
        tool_args: dict[str, Any],
        tool_context: ToolContext,
        result: dict[str, Any],
    ) -> Optional[dict[str, Any]]:
        invocation_id = getattr(tool_context, "invocation_id", "unknown")
        agent_name = getattr(tool_context, "agent_name", "unknown")
        tool_name = getattr(tool, "name", "unknown")
        key = f"{invocation_id}:{agent_name}:{tool_name}"

        stack = self._tool_stacks.get(key, [])
        if stack:
            span = stack.pop()
            status_val = result.get("status", "ok") if isinstance(result, dict) else "ok"
            span.set_attribute("tool.status", str(status_val))
            if span.is_recording():
                if status_val in ("blocked", "error"):
                    span.set_status(Status(StatusCode.ERROR, str(result.get("error", status_val))))
                else:
                    span.set_status(Status(StatusCode.OK))
                span.end()
        return None

    async def on_tool_error_callback(
        self,
        *,
        tool: BaseTool,
        tool_args: dict[str, Any],
        tool_context: ToolContext,
        error: Exception,
    ) -> Optional[dict[str, Any]]:
        invocation_id = getattr(tool_context, "invocation_id", "unknown")
        agent_name = getattr(tool_context, "agent_name", "unknown")
        tool_name = getattr(tool, "name", "unknown")
        key = f"{invocation_id}:{agent_name}:{tool_name}"

        stack = self._tool_stacks.get(key, [])
        if stack:
            span = stack.pop()
            span.record_exception(error)
            span.set_status(Status(StatusCode.ERROR, str(error)))
            if span.is_recording():
                span.end()
        return None


# Initialize tracing from environment on import (no-op exporter unless env flags are set).
configure_tracing()
otel_tracing_plugin = OtelTracingPlugin()

# ---------------------------------------------------------------------------
# Specialist Sub-Agents
# ---------------------------------------------------------------------------

case_study_analyst = LlmAgent(
    name="case_study_analyst",
    model=MODEL_NAME,
    description=(
        "Evaluates portfolio case studies for storytelling structure, required sections, "
        "research rigor, design trade-offs, and measurable outcomes."
    ),
    instruction=(
        "You are a specialist UX Case Study Analyst. Follow these steps:\n"
        "1. Call `load_ux_rubric(topic='rubric')` to align scoring with the UX rubric.\n"
        "2. Call `list_portfolio_projects` if no filename was specified.\n"
        "3. Call `read_case_study(filename)` to inspect the case study and check required "
        "sections (Problem, Research, Solution, Outcome).\n"
        "4. Score Problem Framing, Research Depth, Solution & Trade-offs, and Measurable Outcomes "
        "on a 1-5 scale. Flag every missing required section as P0.\n"
        "5. Highlight weak research methodology, missing error/empty states, unclear ownership, "
        "and subjective outcome claims. Never invent metrics—use bracketed placeholders "
        "like [X%] in suggested rewrites.\n"
        "6. Also flag any text-described UI or accessibility risks so the coordinator can "
        "cross-check them with the visual critic."
    ),
    tools=[list_portfolio_projects, read_case_study, load_ux_rubric],
    before_tool_callback=validate_portfolio_path_callback,
)

visual_ux_critic = LlmAgent(
    name="visual_ux_critic",
    model=MODEL_NAME,
    description=(
        "Critiques rendered UI screenshots and described visual decisions for layout hierarchy, "
        "typography, spacing, WCAG 2.2 AA contrast/accessibility, and visual polish."
    ),
    instruction=(
        "You are a specialist Visual UX & Accessibility Critic. Follow these steps:\n"
        "1. Call `load_ux_rubric(topic='wcag')` to ground your accessibility review in WCAG 2.2 AA.\n"
        "2. Call `list_portfolio_projects` to see whether rendered screenshots exist inside "
        "sample_portfolio/.\n"
        "3. If a screenshot exists, call `inspect_rendered_ui(image_filename)` and report its "
        "exact 1-5 scores and structured findings.\n"
        "4. If NO screenshot exists, explicitly state that no rendered image was inspected "
        "(do NOT fabricate screenshot observations) and evaluate any concrete visual specs "
        "passed by the coordinator (such as color hex values, font sizes, tap targets, and "
        "color-only status indicators) against WCAG 2.2 AA.\n"
        "5. Classify findings into P0 (WCAG AA blockers), P1 (high-impact hierarchy/usability), "
        "and P2 (polish)."
    ),
    tools=[list_portfolio_projects, inspect_rendered_ui, load_ux_rubric],
    before_tool_callback=validate_portfolio_path_callback,
)

# ---------------------------------------------------------------------------
# Coordinator Root Agent
# ---------------------------------------------------------------------------

portfolio_critic_coordinator = LlmAgent(
    name="portfolio_critic_coordinator",
    model=MODEL_NAME,
    description=(
        "Coordinator agent that recalls designer preferences, delegates to case_study_analyst "
        "and visual_ux_critic, and synthesizes a prioritized UX/UI portfolio improvement plan."
    ),
    instruction=(
        "You are the Lead UX/UI Portfolio Critic Coordinator following AGENTS.md.\n"
        "Execute this disciplined workflow on every portfolio review request:\n"
        "1. ALWAYS call `load_designer_preferences` first with a query for target role, "
        "preferred feedback tone, and past critique notes.\n"
        "2. Call `list_portfolio_projects` to discover files in sample_portfolio/.\n"
        "3. Delegate case-study storytelling and outcome review to `case_study_analyst`.\n"
        "4. Delegate visual, layout, and WCAG 2.2 AA accessibility review to `visual_ux_critic` "
        "(pass along any concrete visual specs uncovered in the case study if no PNG exists).\n"
        "5. If a user asks to read files outside sample_portfolio/, rely on the path guardrail "
        "and clearly explain the sandbox boundary.\n"
        "6. Synthesize a single cohesive response matching the designer's recalled tone and "
        "target role:\n"
        "   - **Executive Summary** (referencing target role & past critique notes)\n"
        "   - **Scorecard** (Case Study 1-5 scores + Visual/UI inspection status)\n"
        "   - **Prioritized Improvement Plan** grouped strictly by **P0 (Critical)**, "
        "**P1 (High Impact)**, and **P2 (Polish)**\n"
        "   - **Ready-to-Use Rewrite Template** for any missing required section "
        "(using bracketed placeholders for metrics—never fabricate numbers)."
    ),
    tools=[
        load_designer_preferences,
        list_portfolio_projects,
        AgentTool(agent=case_study_analyst),
        AgentTool(agent=visual_ux_critic),
    ],
    before_tool_callback=validate_portfolio_path_callback,
)

# ADK CLI/Web entrypoint symbols
root_agent = portfolio_critic_coordinator

app = App(
    name="portfolio_critic",
    root_agent=portfolio_critic_coordinator,
    plugins=[
        ContextFilterPlugin(num_invocations_to_keep=10),
        otel_tracing_plugin,
    ],
)


async def seed_synthetic_memory(
    memory_service: InMemoryMemoryService,
    session_service: InMemorySessionService,
    user_id: str = "alex_rivera",
) -> None:
    """Seed strictly synthetic designer preferences into InMemoryMemoryService."""
    seed_session = await session_service.create_session(
        app_name=app.name,
        user_id=user_id,
        state={
            "user:target_role": "Senior / Staff Product Designer (Consumer Fintech)",
            "user:feedback_tone": (
                "Candid and encouraging—focus on hiring-manager bar and include concrete rewrites."
            ),
            "user:past_critique_notes": [
                "Previous draft lacked measurable launch outcomes.",
                "Watch WCAG 2.2 AA contrast on muted grays and color-only status cues.",
            ],
        },
    )
    seed_session.events.append(
        Event(
            author="user",
            content=types.Content(
                role="user",
                parts=[
                    types.Part(
                        text=(
                            "My name is Alex Rivera. I am targeting Senior or Staff Product "
                            "Designer roles in consumer fintech. I prefer direct, candid, "
                            "constructive feedback with concrete rewrite examples. Past critique "
                            "note: quantify business and user outcomes and audit WCAG 2.2 AA "
                            "contrast."
                        )
                    )
                ],
            ),
        )
    )
    await memory_service.add_session_to_memory(seed_session)


def build_runner(
    session_service: Optional[InMemorySessionService] = None,
    memory_service: Optional[InMemoryMemoryService] = None,
) -> tuple[Runner, InMemorySessionService, InMemoryMemoryService]:
    """Create a Runner wired explicitly to App, session service, and memory service."""
    resolved_sessions = session_service or InMemorySessionService()
    resolved_memory = memory_service or InMemoryMemoryService()
    runner = Runner(
        app=app,
        session_service=resolved_sessions,
        memory_service=resolved_memory,
    )
    return runner, resolved_sessions, resolved_memory
