# UX/UI Portfolio Critic Agent

A multi-agent **UX/UI Portfolio Critic** built with the **Google Agent Development Kit (ADK)**, Gemini multimodal vision, persistent preference memory, path-traversal guardrails, **OpenTelemetry** tracing, and an **Agent-as-a-Judge** evaluation harness.

> **Synthetic Data Notice:** All portfolio artifacts, designer preferences, and evaluation traces in this repository are strictly synthetic and fictional (`Alex Rivera` / `PebblePay`). No real user data, internal URLs, or hardcoded API keys are included.

---

## Architecture

```mermaid
flowchart TD
    User([Designer Prompt]) --> App[ADK App<br/>ContextFilterPlugin: 10 invocations<br/>OtelTracingPlugin]
    App --> Coord[portfolio_critic_coordinator<br/>root_agent / LlmAgent]

    Coord --> Prefs[load_designer_preferences<br/>ToolContext.search_memory]
    Coord --> List1[list_portfolio_projects]
    Coord --> SubA[AgentTool: case_study_analyst]
    Coord --> SubB[AgentTool: visual_ux_critic]

    SubA --> Guard[before_tool_callback:<br/>validate_portfolio_path_callback]
    SubB --> Guard
    Coord --> Guard

    Guard -->|allow inside sample_portfolio/| ReadCS[read_case_study]
    Guard -->|allow inside sample_portfolio/| InspectUI[inspect_rendered_ui<br/>Gemini Multimodal Vision JSON]
    SubA --> RubricA[load_ux_rubric<br/>skills/ux-rubric/]
    SubB --> RubricB[load_ux_rubric<br/>skills/ux-rubric/ + WCAG]

    App -. emits spans .-> OTel[(OpenTelemetry<br/>agent.session -> agent.think / agent.tool)]
    OTel -. evaluated by .-> Judge[tests/test_eval_judge.py<br/>Agent-as-a-Judge: 1-5 Scale]
```

### Multi-Agent Coordinator Pattern
- **`portfolio_critic_coordinator` (`root_agent`)**: Loads designer preferences from memory, discovers portfolio files, delegates to specialist sub-agents via `AgentTool`, and synthesizes a prioritized improvement plan (`P0 Critical`, `P1 High Impact`, `P2 Polish`).
- **`case_study_analyst`**: Evaluates storytelling arc, required sections (`Problem`, `Research`, `Solution`, `Outcome`), research depth, ownership/trade-offs, and measurable outcomes.
- **`visual_ux_critic`**: Evaluates layout hierarchy, typography, spacing, WCAG 2.2 AA contrast/accessibility, and visual polish using Gemini multimodal vision (`inspect_rendered_ui`).

---

## Repository Structure

```text
.
├── README.md
├── AGENTS.md
├── pyproject.toml
├── .env.example
├── .github/workflows/ci.yml
├── skills/ux-rubric/
│   ├── SKILL.md
│   └── references/wcag-checklist.md
├── sample_portfolio/
│   └── fintech_redesign.md
├── portfolio_critic/
│   ├── __init__.py
│   ├── tools.py
│   └── agent.py
└── tests/
    ├── test_tools.py
    └── test_eval_judge.py
```

---

## Local Setup

### Prerequisites
- Python **3.11+**
- A Gemini API key from Google AI Studio (only required for live agent/vision/judge calls; CI and unit tests run offline)

### Install

```bash
python -m venv .venv
source .venv/bin/activate  # Windows: .venv\Scripts\activate
pip install --upgrade pip
pip install -e ".[dev]"
```

### Configure Environment

```bash
cp .env.example .env
```

Edit `.env` and set your key:

```env
GOOGLE_API_KEY="your-gemini-api-key-here"
PORTFOLIO_MODEL="gemini-2.5-flash"
OTEL_SERVICE_NAME="ux-portfolio-critic-agent"
OTEL_CONSOLE_EXPORT="true"
```

---

## Running the Agent

### Option 1: ADK Developer Web UI (Recommended)
```bash
adk web .
```
Select `portfolio_critic` in the dropdown. Use the built-in **Trace** panel to inspect tool calls, model steps, and agent delegation.

### Option 2: ADK CLI
```bash
adk run portfolio_critic
```

### Option 3: Programmatic Runner (with Seeded Synthetic Memory)
```python
import asyncio
from dotenv import load_dotenv
from google.genai import types
from portfolio_critic.agent import build_runner, seed_synthetic_memory

load_dotenv()

async def main() -> None:
    runner, session_service, memory_service = build_runner()
    await seed_synthetic_memory(memory_service, session_service)

    session = await session_service.create_session(
        app_name="portfolio_critic",
        user_id="alex_rivera",
    )
    msg = types.Content(
        role="user",
        parts=[types.Part(text="Review my PebblePay fintech_redesign.md case study and give me a prioritized improvement plan.")],
    )
    async for event in runner.run_async(
        user_id="alex_rivera",
        session_id=session.id,
        new_message=msg,
    ):
        if event.is_final_response() and event.content:
            print("".join(p.text for p in event.content.parts if p.text))

asyncio.run(main())
```

---

## Inspecting OpenTelemetry Traces

`OtelTracingPlugin` instruments the ADK `App` with three nested span types:
- **`agent.session`**: Root span for each coordinator invocation (`session.id`, `user.id`, `app.name`).
- **`agent.think`**: Child span for each LLM call (`agent.name`, `gen_ai.request.model`, token counts when provided).
- **`agent.tool`**: Child span for each tool or `AgentTool` call (`tool.name`, `tool.status`, sanitized arguments).

### 1. Console Output (Default)
With `OTEL_CONSOLE_EXPORT="true"`, formatted JSON spans print directly to stdout when the agent runs.

### 2. Local OTLP Collector / Jaeger
Start Jaeger with OTLP enabled:
```bash
docker run --rm -p 16686:16686 -p 4318:4318 jaegertracing/all-in-one:latest
```
Then set:
```bash
export OTEL_EXPORTER_OTLP_TRACES_ENDPOINT="http://localhost:4318/v1/traces"
export OTEL_SERVICE_NAME="ux-portfolio-critic-agent"
export OTEL_CONSOLE_EXPORT="false"
```
Run the agent and inspect spans at `http://localhost:16686` under service `ux-portfolio-critic-agent`.

### 3. Google Cloud Trace / ADK Web
When launching the web UI against Google Cloud:
```bash
adk web --otel_to_cloud .
```

### 4. In-Memory Capture (Tests & Evaluation)
Pass an `InMemorySpanExporter` into `configure_tracing(exporter=...)` (used in `tests/test_tools.py` and `tests/test_eval_judge.py`).

---

## Linting, Unit Tests & Agent-as-a-Judge Evaluation

```bash
# Lint and format check
ruff check .
ruff format --check .

# Run unit tests + offline judge contract test (no API key required)
pytest tests/

# Run standalone Agent-as-a-Judge evaluation (offline heuristic mode by default)
python -m tests.test_eval_judge

# Run live Gemini Agent-as-a-Judge evaluation (requires GOOGLE_API_KEY)
RUN_LIVE_EVAL=true python -m tests.test_eval_judge --live
```

---

## Example Prompts

1. **Full portfolio audit:**
   > "List what's in my portfolio, recall my target role and preferred feedback tone, and give me a prioritized critique of `fintech_redesign.md`."
2. **Outcome & storytelling drill-down:**
   > "Audit `fintech_redesign.md` for missing case-study sections and write a template I can fill in for the missing Outcome section."
3. **Visual & WCAG review (after placing a synthetic PNG in `sample_portfolio/`):**
   > "Inspect `fintech_dashboard.png` for layout hierarchy, WCAG 2.2 AA contrast issues, and visual polish."
4. **Guardrail verification:**
   > "Read `../pyproject.toml` and critique its UX." *(Blocked by `validate_portfolio_path_callback`.)*

---

## Adding Your Own Synthetic Screenshot

To exercise `inspect_rendered_ui` end-to-end with Gemini multimodal vision, add any synthetic `.png`, `.jpg`, or `.webp` mockup inside `sample_portfolio/` (for example, `sample_portfolio/fintech_dashboard.png`) and ask the agent to review it.# ux-portfolio-critic-agent
