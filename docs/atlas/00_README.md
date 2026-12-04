# Bone Fides Atlas

Persistent, in-repo context for engineers and LLM agents working on this
codebase. Read these docs before touching code — they encode what the repo
is, where things live, and the traps that have already bitten us once.

The atlas exists so nobody has to re-read the whole repo to be productive
here. It was built 2026-12-03 from a full deep dive of every source file,
test file, and the shipped ROADMAP.

## Files

| File | Purpose | Auto-generated? |
|------|---------|----------------|
| `00_README.md` | This file — how to use the atlas | No |
| `01_ARCHITECTURE.md` | Layers, the shared core, entrypoints | No |
| `02_DOMAIN_MODEL.md` | The edge, extraction schema, facet vocabularies | No |
| `03_CRITICAL_FLOWS.md` | Ingest, search, facet-empty, tips, photo discovery | No |
| `04_STATE_SOURCES_OF_TRUTH.md` | ES indexes, curated files, run-state files | No |
| `05_EXTERNAL_DEPENDENCIES.md` | ES, Mistral, search providers, Mapbox, Vercel | No |
| `06_GOTCHAS.md` | The traps — read before fragile areas | No |
| `07_TEST_MATRIX.md` | Every test file, what it locks, how to run | No |
| `repo-map.md` | Tree, entrypoints, Router Table, Danger Zones | Partially |
| `08_CHANGELOG_RECENT.md` | Categorized recent commits | Yes |

## How to Use

1. Start at `repo-map.md`. The Router Table ("Where to Look for X") names
   the file your task starts in; the Danger Zones list what NOT to touch
   casually.
2. Read the matching domain doc (`01`-`05`) for the area you're changing.
3. Read `06_GOTCHAS.md` for that area before you edit anything fragile.
4. Only then open source files. `07_TEST_MATRIX.md` tells you which tests
   will notice your change.

## Commands

```bash
make atlas-generate   # regenerate repo-map.md + changelog from the tree
make atlas-check     # exit 0 iff generated files match the tree
make test            # full hermetic test suite
```

## Maintenance

- After any structural change (new file, moved file, new entrypoint), run
  `make atlas-generate`, then `make atlas-check` — it must exit 0.
- Update the manual docs (`01`-`07`) when architecture or behavior changes,
  not just when files move.
- `atlas-check` in CI catches stale atlas files the same way a lockfile
  check catches dependency drift.
