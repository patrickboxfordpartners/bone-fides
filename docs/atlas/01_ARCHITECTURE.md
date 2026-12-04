# Architecture

Bone Fides is a kitchen-lineage explorer for San Francisco restaurants:
type a chef or a kitchen, get back where the kitchen's people came from,
where its alumni went, and a cited source link on every move. The corpus
is built by Mistral structured extraction over public food-media articles,
gated by a citation check, indexed into Elasticsearch, and served by two
deliberately-identical HTTP servers.

## Layers

```
READING-LIST.md (curated 3-column source list)
        |
        v
src/            fetch -> extract -> build_edge_doc -> index_edges
        |
        v
Elasticsearch   bone-fides-edges (canonical corpus, ~9.3k docs)
        |
   +------------+-------------------------------+
   |                                            |
   v                                            v
ui/server.py  (local twin)            vercel-app/api/search.py (prod twin)
   |                                            |
   v                                            v
explorer / landing / method pages          same pages, serverless
```

`vercel-app/build.sh` copies every ui/ asset and shared module into the
Vercel bundle; `tests/test_twin_parity.py` AST-compares the two servers.

### `src/` — shared library

- `es.py` — ES client (`make_client()`), `find_edges` (RRF hybrid search),
  index/bulk helpers. All project scripts use `make_client()`.
- `extract.py` — Mistral structured extraction + `parse_extraction` gates.
- `fetch.py` — article fetch + published-date patterns (`_PUB_PATTERNS`).
- `sources.py` — loads the 3-column READING-LIST.md format.
- `venue_aliases.py` — venue-name normalization + human alias rulings.
- `roles.py` / `eras.py` / `hoods.py` — the three facet vocabularies.
- `search.py` — the external web-search provider chain (venue photo
  discovery). NOT the Elasticsearch search path — that's `es.py`.
- `pipeline.py` — fetch->extract loop over the reading list.
- `cli.py` — `ingest` (write side) and `ask` (read side) entrypoints.

### `ui/` — local twin

`ui/server.py` is a stdlib HTTP server: `/api/search`, `/api/suggest`,
`/api/tip`, `/api/stats`, `/method`. Pages: `explorer.html`, `landing.html`,
`method.html` (vanilla JS, no build step). Data snapshots served alongside:
`city_venues.json`, `venues_geo.json`, `venue_aliases.json`,
`venue_sites.json`, `score_sample.json`.

### `vercel-app/` — prod twin

`vercel-app/api/search.py` is the Vercel serverless handler. The bundle
has NO `src/` package — everything is stdlib-only inline copies, and
`build.sh` must copy every ui/ asset the pages reference. Vercel's
filesystem is read-only, which is why tips go to an ES index, not a file.

## The twins rule

Every server-side feature must exist in BOTH twins, behaviorally identical.
Allowed divergences are documented in `tests/test_twin_parity.py`; anything
else is drift. Historical example: prod returned `source_image` on edges
while the local twin lacked it. Change both servers + run build.sh, or you
ship a bug to exactly one runtime.

## Entrypoints

| Path | What it is |
|------|------------|
| `ui/server.py` | Local twin HTTP server |
| `vercel-app/api/search.py` | Prod serverless handler (under `api/`) |
| `src/cli.py` | CLI: `python -m src.cli ingest` / `ask` |
| `ui/geocode.py` | One-off geocoding helper |

## Data-run / ops scripts (`src/`)

Scrape planning and growth: `plan_chron.py` / `grow_chron.py`
(`grow_chron` expects `data_chron_urls.json` from `plan_chron` and records
processed URLs in `data_seen_urls.json`), `plan_corpus.py` /
`grow_corpus.py`. Corpus backfills: `stamp_role_buckets.py`,
`stamp_era_hoods.py`, `stamp_score_sample.py`. Photo discovery:
`venue_images.py`, `backfill_images.py` (official sites only,
license-clean). Tips triage: `review_tips.py`. Plus one-off helpers
`fix_patterson_venue.py` (a data fix) and `vercel_env_set.py` (env
plumbing).
