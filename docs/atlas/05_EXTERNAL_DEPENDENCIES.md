# External Dependencies

There is no root package manifest. The venv is `.venv` (Python 3.14) and
`vercel-app/requirements.txt` is stdlib-only — the Vercel bundle must
never depend on packages it can't import.

## Elasticsearch (expired — no longer a runtime dependency)

The serverless trial cluster expired in December 2026. The web read path
no longer touches it: `src/local_index.py` answers the same requests from
the committed `ui/edges.json`, so production has no search vendor at all.
`find_edges` still sends its RRF request (fuzzy `match` + `sparse_vector`,
rank_constant 20); the local index drops the `sparse_vector` leg (no
embedding model) and ranks by BM25 with Elasticsearch AUTO fuzziness. The
offline ingest/tips/stamp scripts still import the ES client and need a
cluster to run. Details in `04_STATE_SOURCES_OF_TRUTH.md`.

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
filesystem is read-only: that constraint drove tips to the Vercel Blob
store (`src/tips_store.py`) and requires `build.sh` to copy every ui/ asset
into the bundle.

Optional integrations: Upstash Redis / Vercel KV REST (`UPSTASH_REDIS_REST_URL`
+ `UPSTASH_REDIS_REST_TOKEN`, or `KV_REST_API_URL` + `KV_REST_API_TOKEN`)
makes `allow_request` a shared fixed-window counter across warm instances,
falling back to in-process memory on any failure. Blob stores tips under
`TIPS_BLOB_STORE_ID` when set (use a private store); the stored doc carries
only a salted `ip_hash`, never the raw submitter IP.

## Google Fonts

Fraunces (variable) is the only font, loaded via fonts.googleapis.com.
See DESIGN.md for the full type scale — single-family, light weights,
emphasis via italic terracotta.

## Ingest-time web

Fetching public food-media articles only. The corpus deliberately uses
public sources (no Yelp or other proprietary data), and READING-LIST.md
is the allowlist — a source is ingested if and only if it's on the list.
