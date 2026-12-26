# Bone Fides

A kitchen-lineage explorer for San Francisco. Type a restaurant or a chef and
get its bone fides: where the kitchen's people came from and where its alumni
went, with a cited article on every edge.

The corpus is built from public food journalism (Eater SF, the Chronicle,
SFGate). Mistral extracts person/venue moves from each article, a citation gate
keeps only moves the quoted text actually states, and the committed corpus
(`ui/edges.json`) is served in-process (`src/local_index.py`: BM25 with
fuzzy matching — no hosted search service).

## Layout

| Path | What it is |
|---|---|
| `src/` | The library. `dossier.py` is all query/dossier logic for the web API; `es_query.py` builds the search request and `local_index.py` answers it from the corpus; `es.py` offline doc building (legacy ES client for offline writers); `corpus_store.py` the local write store; `extract.py`, `fetch.py`, `pipeline.py` the extraction pipeline; `venue_images.py`, `hoods.py`, `eras.py`, `roles.py`, `venue_aliases.py` corpus enrichment. |
| `scripts/` | Command-line entry points: corpus planning and growth, backfills, tip triage, image publishing. Run from the repo root. |
| `ui/` | The front end — seven single-file pages (`landing.html`, `explorer.html`, `tree.html`, `connect.html`, `ledger.html`, `numbers.html`, `method.html`), the shared renderers (`lineage.js`), the committed data the pages read (`graph.json`, `gate_stamp.json`, `tree_cards.json`), and `server.py`, the local demo server. |
| `vercel-app/` | The Vercel deployment. `api/search.py` is the one Python function; `build.sh` assembles everything else from `ui/` and `src/` at deploy time. |
| `crawl/` | Crawl plans and caches the scripts read and write (URL lists, seen URLs, image records). |
| `tests/` | pytest suite. |
| `docs/` | `DESIGN.md` (visual design), `ROADMAP.md` (specced next steps). |
| `READING-LIST.md` | The seed source list `src/sources.py` parses. |

`ui/server.py` and `vercel-app/api/search.py` are thin HTTP adapters around
`src.dossier.dispatch()`, so the local demo and the deployed site run the same
code. `tests/test_shared_core.py` keeps it that way.

`GET /api/health` returns `{"status":"ok","edges":<n>,"graph_built_at":...}`
(503 when the index cannot be read). Errors are logged as one structured JSON
line on stderr (`{"event":"search_error"|"dispatch_error"|"health_error",...}`)
so Vercel log drains or alerts can match them.

## Run locally

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
cp .env.example .env          # MISTRAL_API_KEY for ingest; MAPBOX_TOKEN for the map (ELASTIC_* offline only)
.venv/bin/python ui/server.py # http://127.0.0.1:8017
.venv/bin/python -m pytest -q
```

## Build the corpus

```bash
.venv/bin/python -m src.cli ingest                 # READING-LIST.md -> Mistral -> crawl/corpus.sqlite
.venv/bin/python scripts/plan_corpus.py            # Eater SF URL plan -> crawl/eater_urls.json
.venv/bin/python scripts/grow_corpus.py            # discover, extract and index more articles
.venv/bin/python scripts/plan_chron.py && .venv/bin/python scripts/grow_chron.py   # same for the Chronicle
.venv/bin/python scripts/build_graph.py            # rebuild ui/graph.json (the tree/connect/ledger views); --check verifies it is current
.venv/bin/python scripts/build_graph.py --cards    # also refresh the per-kitchen share cards (headless Chrome + the Blob store); ui/tree_cards.json is the map crawlers' og:image comes from
.venv/bin/python scripts/render_tree_cards.py      # the cards alone, incremental: only kitchens whose figures or drawn tree changed; --all re-renders every ledger kitchen
.venv/bin/python scripts/stamp_score_sample.py     # re-measure the lineage-score sample
.venv/bin/python scripts/measure_gate.py --stamp   # re-measure gate precision into ui/gate_stamp.json; --check verifies
.venv/bin/python -m src.cli ask "Betelnut"         # query from the shell
```

Backfills that stamp derived fields onto existing docs live in
`scripts/stamp_*.py`. Reader tips (`POST /api/tip`) go to a separate
`bone-fides-tips` index and are triaged with `scripts/review_tips.py`; nothing
enters the corpus without the citation gate.

## Venue photos

`src/venue_images.py` resolves a photo per venue (the venue's own site first)
and downloads it into `ui/venue-images/` (gitignored).
`scripts/publish_venue_images.py` uploads those files to the
`bone-fides-venue-images` Vercel Blob store and rewrites
`crawl/venue_images.json` to the public URLs. It needs
`VENUE_IMAGES_READ_WRITE_TOKEN`, which the Vercel project already has.

## Deploy

The Vercel project `bone-fides` (team pat-mitchells-projects) deploys from
`main` with root directory `vercel-app/` and "Include source files outside of
the Root Directory" on. `build.sh` copies the pages into `public/` (the only
static output) and the dossier modules and data files into `api/_lib/`. Every
branch push gets a preview deployment.

Environment variables on the project: `MAPBOX_TOKEN` (the only one the
request path needs) and `VENUE_IMAGES_READ_WRITE_TOKEN` (tips Blob writes).
Optional: `TIPS_HASH_SALT` salts the submitter-IP hash stored on tips;
`TIPS_BLOB_STORE_ID` points tips at a private Blob store;
`UPSTASH_REDIS_REST_URL`/`UPSTASH_REDIS_REST_TOKEN` (or the Vercel KV
`KV_REST_API_*` pair) switch rate limiting from per-instance memory to a
shared Upstash/KV counter. `ELASTIC_*` are offline-script-only now. The
site's canonical host is `https://bonefides.app`.
