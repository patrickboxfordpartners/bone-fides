# Architecture

Bone Fides is a kitchen-lineage explorer for San Francisco restaurants:
type a chef or a kitchen, get back where the kitchen's people came from,
where its alumni went, and a cited source link on every move. The corpus
is built by Mistral structured extraction over public food-media articles,
gated by a citation check, stored in the local corpus store
(`crawl/corpus.sqlite`) and exported to the committed `ui/edges.json`, and
served by two thin HTTP adapters over one shared core (`src/dossier.py`).

## Layers

```
READING-LIST.md (curated 3-column source list)
        |
        v
src/            fetch -> extract -> build_edge_doc -> corpus_store (sqlite)
        |
        v
ui/edges.json   committed served corpus (6,288 cited moves), read by local_index
        |
        v
src/dossier.py  (one shared web core: dispatch + all handlers)
        |
   +------------+-------------------------------+
   |                                            |
   v                                            v
ui/server.py  (local adapter)       vercel-app/api/search.py (prod adapter)
   |                                            |
   v                                            v
explorer / landing / method pages          same pages, serverless
```

`vercel-app/build.sh` assembles the deploy dir: ui/*.html -> `public/`,
the shared modules (`dossier`, `es_query`, `roles`, `venue_aliases`) and
ui data files -> `api/_lib/`, which the handler imports.
`tests/test_shared_core.py` fails if either adapter grows a copied
dossier function.

### `src/` — shared library

- `dossier.py` — the shared web core: `dispatch()` and every API handler
  both servers route through. Server logic is implemented once, here.
- `es_query.py` — the query construction dossier uses (kept importable by
  the Vercel bundle).
- `es.py` — offline doc builder (`build_edge_doc`) and the legacy ES client
  for writers; the request path uses `local_index.py` instead.
- `local_index.py` — in-memory BM25/fuzzy index over `ui/edges.json`;
  `dossier.make_client` returns it.
- `corpus_store.py` — local SQLite write store and per-URL resume ledger.
- `extract.py` — Mistral structured extraction + `parse_extraction` gates.
- `fetch.py` — article fetch + published-date patterns (`_PUB_PATTERNS`).
- `sources.py` — loads the 3-column READING-LIST.md format.
- `venue_aliases.py` — venue-name normalization + human alias rulings.
- `roles.py` / `eras.py` / `hoods.py` — the three facet vocabularies.
- `search.py` — the external web-search provider chain (venue photo
  discovery). NOT the Elasticsearch search path — that's `es.py`.
- `pipeline.py` — fetch->extract loop over the reading list.
- `cli.py` — `ingest` (write side) and `ask` (read side) entrypoints.

### `ui/` — local adapter + pages

`ui/server.py` is a stdlib HTTP adapter that dispatches every API route
(`/api/search`, `/api/suggest`, `/api/tip`, `/api/stats`, `/method`) to
`src.dossier.dispatch()`. Pages: `explorer.html`, `landing.html`,
`method.html` (vanilla JS, no build step). Data snapshots served alongside:
`city_venues.json`, `venues_geo.json`, `venue_aliases.json`,
`venue_sites.json`, `score_sample.json`.

### `vercel-app/` — prod adapter

`vercel-app/api/search.py` is the Vercel serverless handler — the same
thin adapter over `src.dossier.dispatch()`. Its bundle has no `src/`
package; `build.sh` copies the shared modules into `api/_lib/` for it to
import, along with every ui/ asset the pages reference. Vercel's
filesystem is read-only, which is why tips go to an ES index, not a file.

## The shared core rule

Every server-side feature is implemented once, in `src/dossier.py`. The
two adapters stay thin: `tests/test_shared_core.py` fails if either one
grows a copied dossier function, and locks the behaviour the old
hand-maintained-copy parity test used to protect. Historical example of
the failure mode this prevents: prod returned `source_image` on edges
while the local server lacked it — drift between two copies that a
single shared core makes structurally impossible.

## Entrypoints

| Path | What it is |
|------|------------|
| `ui/server.py` | Local adapter HTTP server |
| `vercel-app/api/search.py` | Prod serverless handler (under `api/`) |
| `src/cli.py` | CLI: `python -m src.cli ingest` / `ask` |
| `scripts/geocode.py` | One-off geocoding helper |

## Data-run / ops scripts (`scripts/`)

Scrape planning and growth: `plan_chron.py` / `grow_chron.py`
(`grow_chron` expects `crawl/chron_urls.json` from `plan_chron` and
records processed URLs in `crawl/seen_urls.json`), `plan_corpus.py` /
`grow_corpus.py`. Corpus backfills: `restamp_corpus.py`,
`stamp_score_sample.py`, `export_edges.py`. Photo discovery:
`src/venue_images.py`, `scripts/backfill_images.py` (official sites
only, license-clean), published to Blob by
`scripts/publish_venue_images.py`. Tips triage: `review_tips.py`. Plus
`vercel_env_set.py` (env plumbing) and other one-off helpers.
