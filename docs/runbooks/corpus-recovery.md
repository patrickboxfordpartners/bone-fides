# Runbook: finish the corpus recovery

The ES trial expired in December 2026; the 4,323 gate-failing moves were
re-extracted from the surviving URL ledger under a hard spend cap. This is
the finish line once `scripts/recover_corpus.py` has run.

## 1. Confirm the run is done

```bash
pgrep -f recover_corpus || echo "not running"
.venv/bin/python -I -c "
import sys; sys.path.insert(0,'.')
from src import corpus_store
print('ledgered:', len(corpus_store.done_urls()), 'urls')
print('stored:', corpus_store.counts())"
```

`counts()` is `(stored, gate_passing)`. Expect ~9,000+ ledgered URLs and
stored edges in the 8,000–10,000 range (the 2007–2026 archive, retrieval
variance aside). Failures are logged and never ledgered, so a second run
picks them up.

## 2. Export the served corpus

```bash
.venv/bin/python scripts/export_edges.py
```

- Reads `crawl/corpus.sqlite`, dedupes move identities, joins the image
  registry, and refuses to shrink `ui/edges.json` without `--force`.
- Sanity: printed count should be ≥ the current 4,436 and every row
  gate-passing.

## 3. Rebuild the graph the showpiece pages read

```bash
.venv/bin/python scripts/build_graph.py            # writes ui/graph.json
.venv/bin/python scripts/build_graph.py --check    # then: must say up to date
```

## 4. Refresh the share cards (optional, needs Chrome + Blob)

```bash
.venv/bin/python scripts/build_graph.py --cards
```

Incremental — only kitchens whose name/reach/stars changed re-render.

## 5. Verify and ship

```bash
make test            # expect all green, watch test_timeline's skip count
make atlas-check     # exit 0
git checkout -b feat/corpus-recovered && git add ui/edges.json ui/graph.json ui/tree_cards.json
```

Commit, PR, merge (merge = deploy). Then verify live:

```bash
# stats edges should match the export count; a dossier should render
python3 -I -c "import urllib.request,json;print(json.load(urllib.request.urlopen('https://bone-fides.vercel.app/api/stats')))"
```

## Housekeeping

- `scripts/restamp_corpus.py` — run after any facet-vocabulary change,
  then re-export (step 2).
- `crawl/corpus.sqlite*` and `crawl/recovery_*.log` are gitignored; the
  committed product artifacts are `ui/edges.json` and `ui/graph.json`.
- Spend guard: `--budget-usd` stops the run before crossing the cap; the
  ledger makes topping up a resume, not a restart.
