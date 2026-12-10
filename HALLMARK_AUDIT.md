# Trust Analyzer Hallmark audit

Audited on December 10, 2026 using the workspace Hallmark 2.0.0 installation. The audit used custom mode, the atmospheric genre and app-screen scope. The design centers on following the score back to the evidence while retaining the obsidian, orange and industrial globe identity.

## Baseline and result

| Hallmark tier | Baseline | Final |
| --- | ---: | ---: |
| Floor failures | 10 | 0 |
| Open Reflex findings | 63 | 0 |
| Documented Reflex waivers | 0 | 1 |
| Warnings | 5 | 0 |

The six rendered routes were Analyze, Scan History, Reports, Learn, API Documentation and Settings. Hallmark’s browser pass ran against the production build served by FastAPI. Its baseline command suppresses the Hallmark authoring stamp gate. A separate initial static run identified the missing stamp, which is now present.

The preservation check matched **10/10 links, 5/5 fields, 39/39 handlers and 19/19 headings**. The browser evidence covers the six routes, the assistant and navigation drawers, all seven evidence tabs, and initial, scanning, completed, invalid, blocked and empty states. A scan of a public website populated the completed screens.

## Findings and disposition

| Tier | Finding | Resolution |
| --- | --- | --- |
| Floor | Settings’ Clear history action wrapped at 320px. The drawer used viewport width and an overflow rule that could interfere with scrolling. | Let the action move to its own row on narrow screens. Size drawers against the available width and lock the underlying scroll while a dialog is open. |
| Floor | The globe canvas painted over its negative-margin caption. | Give the caption a separate layout row and compact the globe once scan results are available. |
| Floor | Disabled actions relied on opacity. Several surface and decoration colors bypassed semantic variables. | Give disabled actions their own text, border and surface colors. Move retained colors into tokens and remove the broad hero wash. |
| Floor | The globe rotated indefinitely without a pause control beside it. | Add a keyboard-accessible pause and play control. The renderer stops drawing while paused and falls back to a static globe under reduced motion. |
| Floor | The mobile Analyze panel clipped the URL field and button focus rings. | Let the panel paint its outlines into the surrounding gutter. |
| Floor | The assistant entrance faded text and surfaces together, lowering contrast during the transition. | Keep the horizontal entrance and remove the opacity animation. |
| Reflex | Off-scale spacing and missing pressed feedback made similar interactions feel inconsistent. | Use a shared 4px spacing scale and add consistent pressed states. |
| Reflex, waived | Gate 38iii flagged the orange second line of the Analyze heading. | Keep the approved two-line lockup as the app’s one accented heading. The waiver is recorded in the stylesheet. |
| Finish | The completed page still gave the globe nearly the same prominence as the evidence. The assistant was an entire clickable panel. | Contract the globe after completion and give the assistant a clearly named action. |
| Finish | Settings used a 44px orange checkbox, and evidence shortcuts could land behind an old search filter. | Use a 20px checkbox within a full clickable row. Clear incompatible filters when a category or assistant reference opens findings. |

The independent review checked initial and completed layouts on desktop and mobile. Its last two findings were the clipped focus outlines and oversized Settings checkbox. Both were corrected and confirmed in Chromium.

The globe is labeled illustrative. Loading describes the real pending request. The grade, coverage, risk summary and evidence still come from the current scan. The dashboard explains that a score cannot guarantee safety, and the assistant identifies rule-based answers.

## Evidence

[Hallmark baseline JSON](../.codex/visualizations/2026/12/10/01a2600f-7012-75d0-a4e4-f3571f8e1839/hallmark-evidence/before/hallmark.json) · [Hallmark final JSON](../.codex/visualizations/2026/12/10/01a2600f-7012-75d0-a4e4-f3571f8e1839/hallmark-evidence/after/hallmark.json) · [Functional and visual checks](VISUAL_QA.md)
