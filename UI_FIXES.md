# Trust Analyzer UI fixes

| Severity | Improvement | Files |
| --- | --- | --- |
| High | Unclipped mobile scan focus, non-wrapping Settings action and viewport-safe drawers. | [styles.css](frontend/src/styles.css) |
| High | Visible globe pause and play that stop and restart the render loop. Static fallback remains available. | [Globe.tsx](frontend/src/components/Globe.tsx), [globeRenderer.ts](frontend/src/components/globeRenderer.ts) |
| High | Removed the assistant entrance fade to keep its text fully opaque while moving. | [styles.css](frontend/src/styles.css) |
| Medium | Clear stale finding filters on category and assistant navigation. Focus the result header when reopening a saved report. | [App.tsx](frontend/src/App.tsx), [FindingsPanel.tsx](frontend/src/components/FindingsPanel.tsx) |
| Medium | Give completed results more room, remove the ambient hero wash, add the explicit assistant action and separate the globe caption from its canvas. | [App.tsx](frontend/src/App.tsx), [Globe.tsx](frontend/src/components/Globe.tsx), [styles.css](frontend/src/styles.css) |
| Medium | Add disabled and pressed styles, unify the spacing and type scales, and use a compact Settings checkbox with a full-row target. | [styles.css](frontend/src/styles.css) |
| Low | Keep the submitted URL stable while scanning, state when findings will appear, and provide a readable fallback when scripting is disabled. | [ScanForm.tsx](frontend/src/components/ScanForm.tsx), [index.html](frontend/index.html) |
| Low | Load the small same-origin report favicon without adding it to the lazy-load queue. | [ScoreDial.tsx](frontend/src/components/ScoreDial.tsx) |

The production web bundle was rebuilt in `static/dist`. FastAPI endpoints, scanner scoring, URL safety rules and assistant response generation were preserved.
