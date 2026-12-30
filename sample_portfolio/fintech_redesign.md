# PebblePay — Mobile Budgeting & Bill-Split Redesign

**Designer:** Alex Rivera (Product Designer)  
**Timeline:** 4 weeks (Q2 2025)  
**Platform:** iOS & Android  
**Note:** Synthetic fictional case study created for portfolio critique testing.

## Problem

PebblePay is a consumer budgeting and bill-splitting app. Our existing mobile dashboard felt dated and cluttered, so leadership asked me to modernize the visual look and make it feel sleeker for Gen Z and millennial users. Users sometimes complained that splitting dinner bills took too many taps, and the home screen had too many cards.

## Research

I didn't have much time for a formal research study, so I chatted informally with 5 friends and teammates who use budgeting apps. Most of them said they preferred "clean, minimal fintech apps" and disliked bright warning colors. Based on those conversations and browsing popular banking apps for inspiration, I decided to strip back text labels and emphasize a minimalist aesthetic.

## Solution

I redesigned the core dashboard and bill-split flow directly in high-fidelity Figma frames:

- **Minimalist Dashboard:** Replaced bordered transaction rows with open whitespace and subtle dividers. To keep the screen calm and airy, I styled secondary body text and merchant metadata in light gray (`#B5B5B5`) on a pure white (`#FFFFFF`) background.
- **Compact Currency & Fee Microcopy:** Reduced helper text, split-breakdown fees, and billing dates to `12px` so more transactions fit above the fold.
- **Color-Coded Status Dots:** Replaced text pills ("Overdue", "Pending", "Settled") with clean `8px` circular dots—red for overdue bills, amber for pending, and green for settled—with no accompanying text labels or icons.
- **Streamlined Action Bar:** Added a compact horizontal row of `28px × 28px` icon-only quick actions (Send, Split, Export, Archive) without text labels or tooltips.
- **Visual Reference:** The primary redesigned screen is planned for `fintech_dashboard.png` *(not yet exported to `sample_portfolio/`)*.

I focused solely on the happy-path dashboard and split-creation screen; error states, failed transfer recovery, empty states for new accounts, and screen-reader behavior were deferred to engineering later.

## Next Steps

I shared the prototype in a design critique and people seemed to really like the cleaner look. Next quarter, I hope to explore dark mode, add animated confetti when a bill is settled, and maybe look into analytics once the team has bandwidth.
