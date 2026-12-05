# Bone Fides — Agent On-Ramp

Bone Fides is a kitchen-lineage explorer for San Francisco restaurants:
Mistral extracts cited career moves from public food-media articles, they
land in the local corpus store behind a citation gate (crawl/corpus.sqlite;
the served corpus is the committed ui/edges.json, answered in-process by
src/local_index.py — the ES trial expired), and two thin servers (a
local stdlib server and a Vercel serverless function) both dispatch to one
shared core, `src/dossier.py`, which serves the explorer UI. The citation
gate is the product; everything else protects it.

## Atlas first

`docs/atlas/` is the map of this repo — read it before reading code.
Start at `docs/atlas/repo-map.md` (Router Table + Danger Zones), then the
domain doc matching your task (`01`-`05`), then `06_GOTCHAS.md` for the
area you're touching. The atlas encodes everything a deep read would
tell you; do not bulk-read the repo.

## Two-agent workflow

- **Agent A (implement):** repo-map Router Table -> matching domain doc
  -> named source files -> implement. Read `06_GOTCHAS.md` before
  editing fragile areas.
- **Agent B (review):** diff against `06_GOTCHAS.md`, re-verify the flow
  in `03_CRITICAL_FLOWS.md`, confirm test coverage via
  `07_TEST_MATRIX.md`, run `make test`.

## Working rules

1. Read the atlas before coding. Never bulk-read the repo.
2. Shared core rule: server logic lives once in `src/dossier.py`.
   `ui/server.py` and `vercel-app/api/search.py` are thin adapters that
   call `dossier.dispatch()`; `tests/test_shared_core.py` fails if either
   adapter grows a copy of dossier logic. `vercel-app/build.sh` assembles
   the deploy dir (ui pages -> public/, shared modules + data ->
   api/_lib/) at build time.
3. The citation gate (`citation_supported` + `evidence_in_article`) is
   the product. Tips are never auto-ingested; homonyms are never merged.
4. `make test` from the repo root. Watch for skips in test_timeline, not
   just green.
5. After structural changes: update the affected atlas doc, run
   `make atlas-generate`, and `make atlas-check` must exit 0.
6. Never print or commit secrets (`.env`, `vercel-app/.env.local`).
7. The dirty working tree (uncommitted `crawl/venue_images.json` edits,
   untracked `ui/venue-images/` photo cache) is deliberate — never clean
   or revert it.
8. UI work follows DESIGN.md (warm-dark parchment, Fraunces only,
   evidentiary voice).

## Commands

```bash
make test                    # full hermetic test suite
make atlas-generate          # regenerate docs/atlas generated files
make atlas-check             # must exit 0 after generate
python -m src.cli ingest     # run the fetch->extract->index pipeline
python -m src.cli ask "query"  # read-side probe
```
