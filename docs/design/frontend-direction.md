# Frontend direction (chosen by the user, 2026-12-21)

Source image: `docs/design/frontend-design-directions.png` (five directions). **Chosen: 2 "Guided workflow"**, with the citations side panel idea from 1, and the dashboard / library idea from 5 as separate pages.

## Layout
- **Header bar** (navy): product mark and name; the page or RFP title with its status badge; right side: autosave state text ("All changes saved"), **Send for review**, **Final approval**, **Export** menu. (The mock's "Save Draft" button is replaced by autosave: drafts are saved on every change, so the honest UI is a status text, not a fake button.)
- **Left rail** (navy), two modes: on the dashboard/lists it is navigation (Dashboard, RFPs, Templates, Approvals = RFPs in review); inside an RFP it is the vertical **stepper**: 1 Upload requirements, 2 Review summary, 3 Select template, 4 Draft & refine, 5 Approve & export. Done steps show a check, the current step is highlighted in blue, later steps are muted. Done steps are clickable to go back.
- **Step 4 workspace**: title "Draft & Refine Slides"; a draft card (slide count, template used); a **slide thumbnail strip** (select a slide, keyboard navigable); the selected slide's editable title/body; the **chat** with suggestion chips and an input "Ask to draft, refine, or adjust the slides..." with a green Send button; a **Source citations** side panel for the selected slide ("N matches from past RFPs" with a card per past RFP, or "Model-generated (no past RFP source)", and an "edited since drafting" warning).
- **Dashboard**: welcome text, the five quick-step cards (Upload Requirements, Review Summary, Select Template, Draft & Refine, Final Approval & Export), a "Recent RFPs" table (RFP, Status, Updated; links to open), and a "Templates" strip.
- Omitted on purpose (not backed by anything real): Settings, Library as a separate page from Templates, Past RFPs as a separate page (it is the RFPs list filtered to Approved), a login/avatar.

## Tokens (sampled from the image; adjust for contrast, do not guess new hues)
- Navy rail/header `#15395d` (text on it white); app background white / very light grey `#f5f7fa`; cards white with a 1px `#dde3ea` border and 8px radius.
- Primary action green `#217b57` (hover darker); active step blue `#27639f`; accent light `#e1e7f9`; thumbnail blue `#1557b7`.
- Status badges: Draft = grey (`#e8ecef` bg, dark text), In review = blue (`#e1e7f9` bg, `#1d4f8a` text), Approved = green (`#dff3ea` bg, `#14583f` text), AI-proposed template = existing `.badge-ai`.
- Every text/background pair must reach 4.5:1 (reviewers compute it); keep the existing dark-mode override and reduced-motion handling; mobile: the rail collapses to a top bar/stepper row.
