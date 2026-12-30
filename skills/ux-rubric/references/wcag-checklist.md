# WCAG 2.2 AA Quick Audit Checklist (Portfolio UI)

Reference checklist for evaluating fintech, SaaS, and mobile UI screenshots and design descriptions.

## Perceivable
- [ ] **Normal text contrast (`1.4.3`)**: At least **4.5:1** against its background (avoid light grays like `#B5B5B5` on `#FFFFFF`, which is ~2.0:1).
- [ ] **Large text contrast (`1.4.3`)**: At least **3.0:1** for text `>= 24px` regular or `>= 18.66px` bold.
- [ ] **Non-text contrast (`1.4.11`)**: Interactive borders, chart segments, icons, and focus indicators have at least **3.0:1** contrast against adjacent colors.
- [ ] **Use of color (`1.4.1`)**: Status is **never** communicated by color alone (e.g., overdue bills, failed transfers, gain/loss indicators must also include an icon, label, or pattern).
- [ ] **Readable text sizing**: Body copy stays `>= 14–16px` on mobile; avoid `<= 12px` for essential financial amounts, due dates, or actions.
- [ ] **Reflow & zoom (`1.4.4`, `1.4.10`)**: Layouts tolerate 200% zoom without truncating labels or overlapping currency figures.

## Operable
- [ ] **Target size minimum (`2.5.8`, WCAG 2.2 AA)**: Interactive controls are at least **24×24 CSS px** (recommended **44×44 pt/dp** for primary mobile touch targets and icon-only buttons).
- [ ] **Focus visibility (`2.4.7`, `2.4.11`)**: Keyboard focus indicator is clearly visible and not obscured by sticky headers or bottom bars.
- [ ] **Motion safety (`2.3.3`)**: Respects reduced-motion preferences for transitions and animated charts.

## Understandable
- [ ] **Error identification & recovery (`3.3.1`, `3.3.3`)**: Form and transfer errors specify what went wrong and how to fix it (inline text + action, not toast-only).
- [ ] **Labels & instructions (`3.3.2`)**: Inputs and icon-only controls have visible labels or clear accessible names (no placeholder-only labels).
- [ ] **Consistent navigation (`3.2.3`)**: Primary tabs, back actions, and destructive confirmations behave predictably.

## Robust
- [ ] **Semantic structure (`1.3.1`, `4.1.2`)**: Logical heading hierarchy, accessible names for icon buttons, and live-region announcements for transaction status updates.

## Common Visual Red Flags
| Pattern Found in Case Studies | Severity | WCAG Ref | Recommended Fix |
| --- | --- | --- | --- |
| `#B5B5B5` or muted silver body text on white | P0 | 1.4.3 | Darken to `#595959`+ (`>= 7:1` AAA or `#6B7280` `>= 4.8:1` AA). |
| Red/green dots or badges only for overdue/paid | P0 | 1.4.1 | Pair with explicit text ("Overdue") and distinct icon shape. |
| 24–28px icon-only mobile action buttons | P1 | 2.5.8 | Expand hit area to at least 44×44px on mobile. |
| `12px` currency or legal fee microcopy | P1 | 1.4.3 / 1.4.4 | Increase to `14–16px` with tabular numerals. |
| Missing empty, loading, and failed-payment states | P1 | 3.3.1 / 3.3.3 | Design explicit recovery actions and reassuring microcopy. |
