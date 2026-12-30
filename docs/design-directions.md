# RFP Assistant design directions

These concepts are grounded in the approved use case in `docs/specs/rfp-assistant.md`. They cover the web app's workspace and interaction model. The slide deck theme can still vary by selected RFP template.

## Shared product principles

- Keep the current stage and next action visible from requirements upload through export.
- Make AI-generated content, historical citations, and human-approved decisions visually distinct.
- Keep the user in control of template selection, edits, and finalization.
- Prefer restrained enterprise colors, clear typography, and generous spacing over decorative effects.
- Preserve strong contrast and visible keyboard focus in light and dark appearances.

## 1. Editorial workspace

**Character**: Calm, document-led, and familiar to procurement teams.

**Palette**: Ink `#17212B`, navy `#243B53`, paper `#F7F8FA`, white `#FFFFFF`, slate `#627386`, teal `#147D82`, border `#D8E0E8`, amber `#A85D12`.

**Layout**: A narrow left rail holds the RFP title and four numbered stages. The center is a readable work surface for requirements or slide content. A right contextual panel shows template fit, source RFP citations, or review notes.

**Best fit**: Teams that spend most of their time reviewing detailed requirements and proposal language.

**Trade-off**: The three-column workspace needs careful responsive behavior on smaller screens.

## 2. Guided workflow

**Character**: Structured, reassuring, and optimized for first-time users.

**Palette**: Deep blue `#15324B`, royal blue `#285F9E`, cool white `#F4F7FA`, white `#FFFFFF`, muted blue-gray `#63788B`, green `#26745B`, line `#D6E0E8`, gold `#A87416`.

**Layout**: A prominent stepper anchors a single central task card. Each step explains what the system is doing, what the user should check, and what happens next. Back and continue actions stay in a consistent footer.

**Best fit**: An initial product release where upload, summary correction, template choice, drafting, and finalization need to feel predictable.

**Trade-off**: A strictly sequential flow gives less room for side-by-side review of the deck and its evidence.

## 3. Deck studio

**Character**: A focused authoring tool for iterative slide review.

**Palette**: Midnight `#172033`, steel `#34445B`, cloud `#F3F5F8`, white `#FFFFFF`, blue `#3568B8`, violet `#6652A3`, teal `#247B78`, border `#D8DEE7`, coral `#A8473D`.

**Layout**: A persistent slide-thumbnail strip sits beside a large deck preview. Chat and suggested improvements occupy a collapsible right panel. Citation markers open source passages without leaving the current slide.

**Best fit**: Users who spend most of their time checking and refining generated decks.

**Trade-off**: The layout may overwhelm users before a draft exists, so the early workflow should use a simpler focused view.

## 4. Evidence-first review

**Character**: Trust-centered and designed for defensible procurement decisions.

**Palette**: Charcoal `#202A33`, deep teal `#135B63`, pale teal `#E8F2F1`, ivory `#FAFAF7`, white `#FFFFFF`, slate `#5E6B73`, blue `#315C91`, amber `#99600D`, border `#D9E1DF`.

**Layout**: Each generated section pairs the slide preview with an evidence column. Source passages link to prior RFP identifiers. Model-generated recommendations carry an explicit label. Proposed edits have clear accept, reject, and undo controls.

**Best fit**: Organizations where reviewers need to understand why content was suggested and who approved each change.

**Trade-off**: Evidence panels consume space and should collapse gracefully when a reviewer is focused on presentation quality.

## 5. Library-led dashboard

**Character**: Institutional, organized, and oriented around reuse.

**Palette**: Dark navy `#192C42`, blue `#2D5D88`, warm gray `#F2F1EE`, white `#FFFFFF`, graphite `#39434D`, sage `#557B68`, bronze `#9B7140`, border `#DEDCD6`.

**Layout**: The landing page foregrounds recent RFPs, available templates, and a clear “Start an RFP” action. During drafting, the workspace links template provenance and related historical examples from a compact library drawer.

**Best fit**: Teams that repeatedly prepare similar RFPs and need to browse institutional knowledge.

**Trade-off**: Library navigation can distract from completing a single request unless the active draft remains prominent.

## Recommendation

Use **Guided workflow** as the primary interaction model and borrow **Evidence-first review** for citation and edit-review states. This combination supports the current product scope, communicates human control, and keeps the early upload-to-draft path approachable. Adopt Editorial workspace spacing and typography where requirements text needs extended reading. Reserve Deck studio as a future refinement once the slide editing loop grows beyond the current mock slice.

## Visual and interaction details

- Use one strong blue or teal action color. Reserve green for confirmed success and amber for review-needed states.
- Use a neutral background and white work surfaces with subtle borders instead of heavy shadows.
- Show `AI-proposed`, `From past RFP`, `Edited by you`, and `Finalized` as distinct status labels.
- Display source RFP identifiers beside suggestions that use history. Keep model-generated text explicitly labeled.
- Make finalization a deliberate, clearly named action with the required typed-name confirmation.
- Use a responsive stack on narrow screens. Keep the active step, primary action, and review status visible.
- The existing `frontend/src/styles.css` starts with a neutral surface and blue action token. A future implementation should revisit its `color-scheme: light dark` behavior, since the variables currently switch with the operating-system preference without an in-app theme control.
