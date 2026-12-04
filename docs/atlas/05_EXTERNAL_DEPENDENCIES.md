# External Dependencies

There is no root package manifest. The venv is `.venv` (Python 3.14) and
`vercel-app/requirements.txt` is stdlib-only — the Vercel bundle must
never depend on packages it can't import.

## Elasticsearch (serverless)

Hybrid search: RRF over a fuzzy `match` and a `sparse_vector` retriever
(rank_constant 20). `semantic` is semantic_text with
`.openai-text-embedding-3-small` — embeddings are computed server-side
at index time (hence the bulk retry behavior). This ES version rejects
sparse_vector nested in bool — the reason facets run as post_filter.
Details in `03_CRITICAL_FLOWS.md` and `04_STATE_SOURCES_OF_TRUTH.md`.

## Mistral

`mistral-large-latest`, called with
`response_format={"type": "json_schema", ..., "strict": True}` for edge
extraction. The strict schema plus the parse gates plus the citation
gate are the whole quality story — there is no post-hoc cleanup pass.

## Web-search provider chain (venue photo discovery only)

`src/search.py` is NOT the product search path — it's how venue photos
get discovered. firecrawl -> tavily -> brightdata, with FIRE_CRAWL_FLOOR
200, CALLS_PER_VENUE 4, per-provider credit accounting (firecrawl 2 /
tavily 1 / brightdata 0), BALANCE_TTL 120, SEARCH_PROVIDER override, and
RuntimeError on total failure. SERP parsing (`src/brightdata.py`) raises
on HTML shells instead of returning junk.

## Mapbox

MAPBOX_TOKEN; `ui/map.js` renders pins from precomputed
`venues_geo.json` coordinates. No geocoding API calls at request time.

## Vercel

The prod twin is a Python serverless function (`vercel-app/api/`). The
filesystem is read-only: that constraint drove tips to an ES index and
requires `build.sh` to copy every ui/ asset into the bundle.

## Google Fonts

Fraunces (variable) is the only font, loaded via fonts.googleapis.com.
See DESIGN.md for the full type scale — single-family, light weights,
emphasis via italic terracotta.

## Ingest-time web

Fetching public food-media articles only. The corpus deliberately uses
public sources (no Yelp or other proprietary data), and READING-LIST.md
is the allowlist — a source is ingested if and only if it's on the list.
