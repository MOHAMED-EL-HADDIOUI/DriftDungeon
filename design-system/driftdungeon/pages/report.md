# Experiment report design

> Page-specific implementation contract for DriftDungeon's only user-facing page.
> This refines `../MASTER.md`; the generated MASTER palette is a reference, not a mandate
> to ship its external fonts, GSAP, or red CTA treatment.

## Job and information hierarchy

The reader is a data/platform engineer debugging a completed experiment. The page is a
**complete snapshot**, never a live telemetry dashboard. The reading sequence is:

1. **Verdict** — did the pipeline survive, regress, or fail operationally?
2. **Business deltas** — clean and corrupted values for the same assertion, side by side.
3. **Fault evidence** — injected fault, original row index, and mutation details.
4. **Diagnostics** — command, exit code, logs, and JSON output, collapsed until requested.
5. **Reproduction** — exact scenario path and deterministic seed.

## Visual language: the signal lab

The signature is a quiet four-node experiment trace, not decorative charts. A clean signal
moves through a fault and arrives at a different business outcome. Typography and numbered
records convey the engineering domain; restrained motion and mint/coral contrast distinguish
states. No stock imagery, gradients, chart library, or remote fonts.

| Token | Dark | Light | Use |
| --- | --- | --- | --- |
| Background | `#0b100e` | `#f2f4ee` | Page canvas |
| Surface | `#111915` | `#fbfcf7` | Cards and diagnostics |
| Text | `#eef5f0` | `#17251c` | Primary copy |
| Muted | `#a5b4aa` | `#53675a` | Supporting copy |
| Healthy | `#91e6b6` | `#176b45` | Passed checks and primary action |
| Regression | `#ffad9f` | `#a13927` | Failed checks and changed values |
| Operational error | `#edcc82` | `#775510` | Pipeline/configuration error |

Semantic color is always paired with text and an icon. Fonts use local UI and monospace
stacks to preserve offline portability. Numeric values use tabular figures.

## Shared components

- Sticky header: brand, section navigation, theme control, JSON download.
- Verdict: classification badge, specific diagnosis, contextual next action.
- Experiment trace: clean input → baseline → faults → corrupted run.
- Metrics: assertion totals and seed, not invented performance statistics.
- Assertion cards: clean actual / corrupted actual, expected value, tolerance, result detail.
- Mutation ledger: actual manifest events, original row indexes, fault options.
- Pipeline disclosures: native `<details>` for progressive disclosure.
- Reproduction: copy command with loading, success, and fallback feedback.
- Empty states: no assertions, no mutations, no filter matches, no output, skipped run.

## Behavior and accessibility

- Works as one local HTML file; CSS and JavaScript are embedded. No network requests.
- User content remains Jinja-autoescaped; only bundled static CSS/JS are marked safe.
- JavaScript adds filtering, theme persistence, and clipboard feedback; the report remains
  readable without it.
- Native buttons, anchors, and disclosures support keyboard use. Focus indicators, skip link,
  semantic headings, live status feedback, and explicit outcome text are required.
- Layout supports 375, 768, 1024, and 1440px widths without horizontal page overflow.
- Respect `prefers-reduced-motion`. Use short opacity/transform feedback, not looping effects.
- Print uses a light palette and reveals all assertion cards and diagnostics for archival.

## Verification record

Local Chromium checks covered all four classifications, dark/light switching, filtering,
keyboard disclosures, clipboard fallback, no console errors, no external requests, and
375/768/1024/1440 layout bounds. Checked primary/supporting text and status colors exceed
4.5:1 contrast. Reduced-motion and print behavior were exercised. PNG captures and a PDF
were generated for review; this model cannot inspect image pixels directly.
