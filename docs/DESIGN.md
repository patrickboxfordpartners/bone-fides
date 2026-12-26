# Bone Fides — Design System

Extracted from the landing page (`designs/landing-20261108/finalized.html`,
built with /design-html, Pretext inline tier). Applies to future /design-shotgun
and /design-html runs in this repo.

## Palette

Warm-dark, parchment-ink. Text sits warm, never pure white; backgrounds sit
brown-dark, never pure black.

```css
:root {
  --bg: #171310;        /* page background */
  --bg2: #1f1a15;       /* raised surfaces (cards, slideshow frame) */
  --ink: #efe6d3;       /* primary text, warm parchment */
  --dim: #9b8f7c;       /* secondary text, muted tan */
  --faint: rgba(239, 230, 211, .14);  /* hairline borders */
  --accent: #d08152;    /* terracotta — italic emphasis, key numbers, focus ring */
  --gold: #c2a05a;      /* kickers, labels, links */
  --ok: #8fb996;        /* confidence: corroborated (green) */
  --bad: #d9776b;       /* confidence: thin (red) */
}
```

Confidence gold (single strong source) = `--gold`. Score numbers use `--accent`.

## Type

Single family: **Fraunces** (Google Fonts, variable, opsz 9..144), Georgia serif
fallback. Italic light weights carry emphasis.

```html
<link href="https://fonts.googleapis.com/css2?family=Fraunces:ital,opsz,wght@0,9..144,300..900;1,9..144,300..900&display=swap" rel="stylesheet">
```

| Role | Size | Weight | Notes |
|---|---|---|---|
| Body | 17px, lh 1.6 | 350 | |
| Lede | clamp(19px, 2.2vw, 24px) | 350 | `--dim` |
| Hero h1 | clamp(44px, 7.2vw, 92px), lh .98 | 380, ls −.015em | `<em>` = accent italic 500 |
| Section head | clamp(27px, 3.4vw, 40px), lh 1.12 | 380 | |
| Closing h2 | clamp(34px, 5vw, 62px), lh 1.05 | 380 | |
| Card/dossier head | clamp(24px, 2.6vw, 32px) | 400 | |
| Step h4 | 21px | 480 | |
| Kicker/label | 10.5–11px | — | uppercase, ls .3em, `--gold` |
| Stat number | clamp(30px, 3.6vw, 46px) | 420 | tabular-nums, ls −.01em |
| Small body/captions | 13.5–15.5px | 340–480 | captions italic `--dim` |
| Wordmark | 19px | 560, ls .01em | `<em>` = accent italic |

Weights are light (350–480) with emphasis via 560; never bold-black. Display
sizes are fluid via clamp; small labels fixed.

## Spacing & Layout

```css
--pad: clamp(20px, 5vw, 72px);   /* page gutter */
--measure: 66ch;                  /* body copy max width */
```

- Section rhythm: `padding-top: clamp(48px, 7vw, 88px)`
- Hero: `clamp(56px, 9vw, 108px)` top / `clamp(40px, 6vw, 64px)` bottom
- Hairline dividers: `1px solid var(--faint)`
- Focus ring: `2px solid var(--accent); outline-offset: 3px`
- Uppercase micro-labels always `.18em–.3em` letterspacing

## Motion

Motion is sparse and evidentiary — it reveals the record, never decorates it.
Every animation has a `prefers-reduced-motion: reduce` path that shows the
final state immediately.

- Landing hero tree: the trunk draws down (`vt-draw` 0.55s), branch ticks
  extend (`vt-tick`), and each kitchen rises in with a 90ms stagger
  (`vt-in`). Hovering or focusing a branch lights the path from the root to
  it (`vt-lit`). Reduced motion skips the draw-in entirely.
- Landing lineage ring: arcs draw in (`bf-ring-draw` 0.8s / 0.6s), dots and
  nodes fade in (`bf-ring-in` 0.35s), and the ring turns once every 240s
  (`bf-ring-spin`, paused on hover/focus). Triggered when the section scrolls
  into view via `IntersectionObserver`.
- Landing "Three ways in": the three cards rise 10px and fade in once on
  scroll (`way-in` 0.45s, 110ms stagger); skipped under reduced motion.
- Proof anatomy: the two gate checks tick in one after the other on first view
  (`gate-in` 0.35s, 0.25s apart); skipped under reduced motion.
- Numbers figure bars grow from zero (`grow` 0.8s ease-out, `scaleX`); skipped
  entirely under reduced motion.
- Connect line: each cited step fades in in order (120ms stagger, capped at
  600ms).
- Explorer micro-transitions only: hover `transform .2s`, controls `all .15s`,
  loading bar `width .6s`. No keyframes.
- Map camera: a 600ms `easeTo` when a venue is picked; `duration: 0` under
  reduced motion.
- Reduced motion also disables smooth scrolling and every transition globally.

## Voice

Editorial, evidentiary, restrained. Emphasis = italic Fraunces in terracotta,
not size jumps. Numbers are claims — always tabular, always traceable to a
source link.

## Flagship chrome and views

Seven pages share one chrome (`ui/_chrome.html`, synced into every page by
`scripts/sync_chrome.py`, locked by `tests/test_chrome.py`): a 60px header
with the wordmark and six nav links — the current page's link carries
`aria-current` and the terracotta rule on the header hairline — a shared
footer, and a Menu button below 760px that folds the nav. Without JavaScript
the button stays hidden and the links stay visible.

- **The outline row** (the tree page, the landing hero, specimen lists): one
  indentation level per cited move. The branch rule is a 1px `--dim` hairline
  (5.8:1 on `--bg`); `--faint` sits below 3:1 and never carries a branch.
  Star marks are text glyphs in `--stargold` with an `aria-label` — colour
  alone never carries them. A kitchen name opens its dossier; "tree ↗"
  grows the tree from that node.
- **The line** (the connect page, the landing Connect plate): an ordered
  list. A station is a kitchen; between two stations a hop card — the
  person, their role, the quoted sentence, the source badge, and an arrow
  showing which way the person moved. The spine and the hop dots use
  `--accent`.
- **Figure slots**: every figure on the flagship pages is a `data-fig` slot
  that shows an em dash until its payload arrives. No page types a figure;
  tabular numerals wherever a number lands.
