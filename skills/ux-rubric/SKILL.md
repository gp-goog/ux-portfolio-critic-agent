---
name: ux-rubric
description: On-demand UX/UI portfolio critique rubric covering case-study storytelling, research rigor, measurable outcomes, visual hierarchy, and WCAG 2.2 AA accessibility.
---

# UX/UI Portfolio Critique Rubric

Use this rubric when evaluating case studies and rendered UI screenshots for mid-to-staff product design roles. Always pair visual and accessibility reviews with [`references/wcag-checklist.md`](references/wcag-checklist.md).

## 1. Case Study Scoring (1–5 Scale)

| Dimension | 1 (Missing / Weak) | 3 (Competent) | 5 (Strong / Staff-Level) |
| --- | --- | --- | --- |
| **Problem Framing** | Vague or jumps straight to UI redesign; no user or business stake. | Identifies core user pain and context, limited baseline metrics. | Crisp problem statement with baseline KPIs, constraints, and clear scope. |
| **Research Depth** | Anecdotal only (friends/team), no synthesis or testing. | Includes structured interviews/surveys and basic insights. | Triangulated qual + quant research, usability testing, accessibility checks, and clear insight-to-decision linkage. |
| **Solution & Trade-offs** | Final mockups only; omits alternatives, edge cases, and states. | Explains key flows and some iterations. | Shows explored options, explicit trade-offs, full state matrix (empty/loading/error), and individual role/ownership. |
| **Measurable Outcomes** | Missing `Outcome` section or subjective claims ("users liked it"). | Lists qualitative feedback or partial metrics. | Verified pre/post metrics, business/user impact, launch learnings, and honest next steps. |

### Required Case Study Sections
1. `Problem`
2. `Research`
3. `Solution`
4. `Outcome`

Flag any missing required section as **`P0 — Critical`**.

## 2. Visual UI & Accessibility Scoring (1–5 Scale)

| Dimension | 1 (Critical Issues) | 3 (Acceptable) | 5 (Exemplary) |
| --- | --- | --- | --- |
| **Layout Hierarchy** | Cluttered; competing focal points; unclear reading order. | Logical grouping with minor density or emphasis issues. | Immediate focal clarity, purposeful whitespace, effortless scanability. |
| **Contrast & Accessibility** | Fails WCAG AA contrast, color-only status cues, tiny tap targets. | Mostly compliant with 1–2 minor gaps. | Passes WCAG 2.2 AA throughout; redundant cues (color + icon + text), clear focus/tap targets. |
| **Visual Polish** | Inconsistent spacing, misaligned type scale, unrefined states. | Clean visual execution with small inconsistencies. | Cohesive design system tokens, crisp typographic rhythm, polished microcopy and states. |

## 3. Prioritization Tiers

- **P0 — Critical**: Fix before sharing with hiring managers (missing required sections, WCAG AA blockers, color-only financial alerts, unverified claims).
- **P1 — High Impact**: Major leverage for interview performance (weak research rigor, missing alternatives/trade-offs, unclear ownership, absent error/empty states).
- **P2 — Polish**: Elevates craft signal (type scale tuning, spacing harmony, copy precision, visual storytelling).

## 4. Coordinator Output Template

Synthesize specialist critiques into:
1. **Executive Summary** (tailored to target role and preferred tone)
2. **Scorecard** (Case Study dimensions + Visual/UI status)
3. **Prioritized Improvement Plan** (`P0`, `P1`, `P2` with *Finding*, *Why it matters*, *Concrete fix*)
4. **Suggested Rewrite / Template** (using bracketed placeholders for unmeasured metrics)
