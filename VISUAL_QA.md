# Trust Analyzer visual and functional QA

December 10, 2026. Chrome 158 with Puppeteer Core 26.1.0 on macOS. The baseline used a separate snapshot. The final pass used the rebuilt React bundle served by FastAPI.

## Before and after

### Desktop at 1440px

| Before | After |
| --- | --- |
| ![Baseline completed desktop scan](docs/hallmark/before-desktop.webp) | ![Refined completed desktop scan](docs/hallmark/after-desktop.webp) |

### Mobile at 375px

| Before | After |
| --- | --- |
| ![Baseline completed mobile scan](docs/hallmark/before-mobile.webp) | ![Refined completed mobile scan](docs/hallmark/after-mobile.webp) |

[Baseline screenshots and browser records](../.codex/visualizations/2026/12/10/01a2600f-7012-75d0-a4e4-f3571f8e1839/hallmark-evidence/before) · [Final screenshots and browser records](../.codex/visualizations/2026/12/10/01a2600f-7012-75d0-a4e4-f3571f8e1839/hallmark-evidence/after)

## Browser coverage

| Width | Document width | Controls outside viewport |
| ---: | ---: | ---: |
| 375 | 375 | 0 |
| 390 | 390 | 0 |
| 430 | 430 | 0 |
| 768 | 768 | 0 |
| 1024 | 1024 | 0 |
| 1280 | 1280 | 0 |
| 1440 | 1440 | 0 |
| 1920 | 1920 | 0 |

Each completed layout contained all seven category controls. The keyboard pass traversed 28 tab stops and confirmed indicator styles, while the separate 375px check verified that the URL field and Analyze control no longer clip their outlines. Globe pause held the rendered frame and play resumed it. Reduced motion displayed a painted static globe. Performance checks covered interaction, lazy loading and pausing. Frame rates on physical devices were outside the scope of this desktop browser run.

## Functional checks

| Check | Result |
| --- | --- |
| URL validation and network boundary | Empty input displayed inline guidance. A loopback URL produced the expected HTTP 400 from FastAPI and a visible rejection. |
| Scan, score and loading | A real GitHub scan displayed progress, then **89/100, grade B, 25 of 25 checks with results**. The displayed score matched the API and the JSON export. |
| Findings, evidence and reputation | Category navigation, failed-status filtering, text search, disclosures and raw evidence opened correctly. Reputation and site facts rendered. GitHub returned four crawled pages. |
| Redirect analysis | The HTTPS GitHub scan showed no redirects. A separate real HTTP scan displayed its HTTP 301 hop to HTTPS. |
| Assistant | The rule-based response used the current report and linked to supporting evidence. Copy wrote 422 characters to the clipboard. Clear emptied the conversation, and Escape closed the drawer. |
| History and reports | A saved scan reopened, search showed an empty match, rescan submitted the saved URL, and the export matched the backend score. |
| Navigation and Settings | Routes, mobile menu, motion preference, clear-history cancel and confirmation, Swagger and the no-script fallback worked. |
| Hallmark preservation | 10/10 links, 5/5 fields, 39/39 handlers and 19/19 headings retained. |
| Accessibility automation | axe reported zero WCAG-tagged violations on the completed mobile dashboard and populated assistant at 390px. |
| Production and backend checks | Production bundle built. 258 pytest tests and Ruff passed. |

The deliberate loopback rejection also produced a browser HTTP-400 diagnostic. The application flow produced no new JavaScript exceptions.

[Final Hallmark audit](HALLMARK_AUDIT.md) · [Implemented changes](UI_FIXES.md)
