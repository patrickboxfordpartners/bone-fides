# Critical Flows

Five flows cover essentially every change you'd make. Each names the
files, the gates, and the traps.

## 1. Ingest (write side)

`src/sources.py` loads READING-LIST.md — the 3-column format is
load-bearing; editing the list means keeping all three columns.
`src/pipeline.py` then fetches each URL serially (note: the `fetch_batch`
parameter is accepted but dead — the loop is always serial; the docstring
lies), per-URL try/except so one failed source never kills the run.
`src/extract.py` calls Mistral with a strict json_schema response format;
raw model output goes through `parse_extraction`
(person/venue/confidence/evidence gates) and the citation gate. Surviving
edges get `source_url` tagged, `build_edge_doc` stamps the facets, and
`src/corpus_store.py` stores every doc in `crawl/corpus.sqlite` —
idempotently (an edge re-extracted from the same move is skipped) with a
per-URL resume ledger. Extraction is expensive, so this local file is the
durable landing spot; `scripts/export_edges.py` derives the served
`ui/edges.json` from it. Read side: `python -m src.cli ask`.

## 2. Search (`/api/search?q=...`)

`resolve_query` gates relevance (MAX_QUERY_LEN 120; collectives and junk
queries don't resolve as whole tokens). Resolved queries hit
`src/es_query.py:find_edges`, which builds an RRF request (fuzzy match +
sparse_vector, rank_constant 20, window max(50, size)). Since the ES
cluster expired, `src/local_index.py` answers it from `ui/edges.json`: the
sparse_vector leg contributes nothing, so ranking is BM25 over
person/venue/evidence with AUTO fuzziness. Facets (`role` / `era` /
`hood`) apply as a post_filter over that window (single facet = bare term;
multiple = bool AND).
Only citation-verified edges render. The response assembles dossier +
stats/coverage/pedigree; `/api/suggest` powers typeahead.

## 3. Facet-empty (the honest empty state)

When facets empty the retrieval window itself, query resolution fails
before the facet-aware branch — so the unresolved path probes the
UNGATED record to distinguish "facet emptied a real dossier" from "not
in the record". That probe forwards the role filter and honors the
citation gate. The message names the filter from the server-validated
echo (never from raw user input), discloses coverage (dates on 15%,
neighborhoods on 43%), and offers a clear-filter affordance. Trap: a
size=0 window collects NOTHING for post_filter to gate — probes need a
real, deep window. The completion merge must gate homonym edges through
the same facet gates (an earlier bug pulled ungated edges in).

## 4. Tips (corrections layer)

`POST /api/tip` (singular). Honeypot filled = accepted, never stored.
`allow_request` bucket "tips", 5/hour/IP. Size caps on every field. Doc
goes to the Vercel Blob store as `tips/<stamp>-<random>.json` with status
"open" (`src/tips_store.py`; credential precedence: `TIPS_BLOB_TOKEN`,
then the store-injected `VENUE_IMAGES_READ_WRITE_TOKEN`, then a
`VERCEL_OIDC_TOKEN` exchange at oidc.vercel.com/~token); if the store
fails the route answers 503, never a silent 200. Triage is manual:
`scripts/review_tips.py` lists open tips and marks
resolved/rejected/ingested by re-writing the same blob.
No auto-ingest ever — the inbox exists to protect the citation gate.

## 5. Venue photo discovery

Registry first: `ui/venue_sites.json`. Human-specified website overrides
are used directly without SERP re-resolution; entries marked closed
suppress discovery; keys are the norm() of venue names. Otherwise the
provider chain runs (`src/search.py`): firecrawl -> tavily -> brightdata,
FIRE_CRAWL_FLOOR 200, CALLS_PER_VENUE 4, credits per call (firecrawl 2 /
tavily 1 / brightdata 0), balance cached for BALANCE_TTL 120s,
SEARCH_PROVIDER override respected, `search()` raises RuntimeError on
total failure, and `affordable()` refuses unknown balances. SERP
unwrapping lives in `src/brightdata.py` (`_unwrap` / `_real_url`) and
raises on HTML shells instead of returning junk. Official sites only,
license-clean: lookalike subdomains are rejected (the
richtablesf.nevertrustadame.com phishing case), directories and
platforms rejected, logos never used as hero images, and every photo
renders with a figcaption linking the cited article.
