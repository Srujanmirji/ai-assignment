# Trust Analyzer design system

## Surfaces and status

| Token | Value | Role |
| --- | --- | --- |
| `--canvas` | `#080a0b` | Obsidian page ground |
| `--sidebar` | `#0d1012` | Navigation, inputs and drawers |
| `--surface` | `#111517` | Scores, reports and evidence panels |
| `--raised` | `#171d20` | Selected or hovered surfaces |
| `--ink` / `--secondary` | `#f5f5f5` / `#a1a1aa` | Primary and secondary text |
| `--accent` / `--accent-hover` | `#ff6500` / `#ff8533` | Primary action, current state and scan trace |
| `--focus` | `#ffab73` | Keyboard outlines |
| `--green` / `--amber` / `--red` / `--gray` | `#22e875` / `#ffb020` / `#ff6868` / `#a0aab2` | Passed, partial, failed and unavailable |

Read every outcome through its written label as well as its color. The grade and severity belong to the report. Orange is the interface accent, including the score arc. Disabled controls use their own ink, surface and border tokens.

## Typography and rhythm

- **Space Grotesk** for display headings and the score numeral. Keep the second line of the Analyze heading as the single orange display treatment.
- **Inter** for controls and prose. Use 13px for labels, 14px for interface text and 16px for body text. Section and subsection headings use 20px and 24px.
- **JetBrains Mono** for URLs, times, score details and raw evidence. Use tabular numerals for data that users compare.
- Use the stylesheet’s 4px spacing scale for controls, rows and panels. Use 10px corners for controls and 14px for panels. Group settings and evidence with rules to avoid unnecessary nested cards.

## Interaction

Keep the primary scan action close to the URL field. On completion, reduce the globe’s footprint and move the score, category cards and evidence tabs forward. The score gives the outcome first, the category filters narrow the evidence, and findings disclose the source details on demand.

Keyboard focus uses a solid 2px outline. The navigation and assistant dialogs return focus to their openers when dismissed. Evidence tabs support arrow keys, Home and End. The Settings label supplies the hit area for its compact checkbox.

The globe’s orientation and terrain are illustrative. Use the inline pause control, Settings, or the operating system’s reduced-motion preference to limit motion. In reduced motion the globe stays static and the score appears at its final value.

[Design tokens and implementation](frontend/src/styles.css)
