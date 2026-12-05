# Gotchas

Read the sections touching your change before you edit. Every item here
has already bitten this repo once.

## The shared core

- Server logic is implemented once, in `src/dossier.py`. `ui/server.py`
  and `vercel-app/api/search.py` are thin adapters that call
  `dossier.dispatch()`; `tests/test_shared_core.py` fails if either
  adapter grows a copied dossier function. Historical drift this rule
  prevents: prod returned `source_image` while the local server lacked it.
- `vercel-app/api/` layout trap: root-level globs like `vercel-app/*.py`
  miss `vercel-app/api/search.py`.
- Vercel's filesystem is read-only. `build.sh` must copy EVERY ui/ asset
  the pages reference — the landing page's stats block once drifted
  because an asset didn't make the bundle.
- Facet params arrive plus-encoded: decode with `unquote_plus`, not
  `unquote` (the local adapter once silently dropped plus-encoded facet
  params).
- Adapters may diverge only in plumbing (routing, static serving,
  environment). Anything else belongs in `src/dossier.py`.

## The local index (was Elasticsearch)

- Ingest writes `crawl/corpus.sqlite` (`src/corpus_store.py`), never ES.
  Extraction is paid work: the store is the durable copy, and its
  `sources` ledger makes re-runs resume. Export it to `ui/edges.json`
  (`scripts/export_edges.py`) — the served file is the product artifact,
  the SQLite file is scrape state (gitignored).
- The ES cluster expired; `src/local_index.py` serves `ui/edges.json`. It
  implements ONLY the request shapes dossier/es_query send and raises
  `UnsupportedQuery` on anything else — add a case there (with a test in
  `tests/test_local_index.py`) whenever dossier grows a new query shape.
- `dossier.make_client` is the local index; `src/es.py:make_client` is
  still the real ES factory for offline scripts. Don't repoint
  `es_query.make_client` — `src/es.py` re-exports it to the writers.
- Every `ui/edges.json` row must pass `citation_reason`. If you rebuild it
  (`scripts/export_edges.py`), the export picks the venue spelling each
  quote uses so the gate reads the same words it read at build time.
- Facets are a post_filter over the ranked window. A size=0 window collects
  NOTHING for post_filter to gate — probes need a real, deep window.
- When the gates empty the retrieval window, resolution fails first, so
  the unresolved path probes the UNGATED record to tell "facet emptied a
  real dossier" apart from "not in the record."
- `published_at` is a keyword, not a date, on purpose (raw scraped
  strings; a date mapping would silently drop unparseable values).
  `ensure_index` repairs are allowlisted to 4 fields.
- Bulk indexing retries 4x with backoff (server-side embeddings are
  slow). Ingest being slow is normal, not a hang.
- Project scripts use `src/es.py:make_client()`.

## The citation gate is the product

`citation_supported` + `evidence_in_article`. Weakening it is the one
product-integrity sin. Tips are NEVER auto-ingested; homonyms are NEVER
merged; collectives don't resolve.

## Gate-composition regressions

- Read `tests/test_review_3330654.py` (20 tests) before touching ANY
  gate. It locks: plus-encoded facet params; CLOSED_SF normalization
  (curly apostrophes in "Masa's", case, articles in "The Slanted Door");
  out-of-city parentheticals refusing token-prefix hoods; single-token
  permit keys not prefix-claiming multi-token venues; completion merges
  gating homonym edges; probe role-forwarding + the citation gate; era
  decade suffixes ("1970s" -> pre-1990) without stamping relative dates.

## Venue identity

- Folds then rulings: NFKD, quote/dash normalization, parenthetical
  addresses dropped, leading "The" only when something follows; word
  boundaries ("elfaro" never matches "elfarolito"); `ui/venue_aliases.json`
  rulings override everything; `venue_sites.json` overrides are used
  directly with no SERP re-resolution.

## Files that lie

- `src/sources.py` + READING-LIST.md: the loader is row-tolerant —
  a malformed row is silently skipped, never fatal. The real trap
  is a source quietly vanishing from ingest; a row loads only with
  3 cells and a URL in column 2. Locked by tests/test_sources.py.
- The landing page's stats are placeholders until `/api/stats`
  overwrites them — don't trust committed numbers as data.

## Environment traps

- The RTK hook rewrites shell commands and prepends output headers —
  piped values (especially secrets) come out corrupted. Pipe via Python
  `subprocess.run(input=...)` instead.
- Never print `.env` / `vercel-app/.env.local` contents.
- The dirty working tree (untracked `ui/venue-images/*` photo cache,
  possible uncommitted `crawl/venue_images.json` edits) is deliberate.
  Don't clean, revert, or "tidy" it.
- `tests/test_timeline.py` needs bun (fallback deno -> node) or its
  behavioral tests SILENTLY SKIP while source-shape checks still pass —
  watch the skip count, not just the green.
- Run tests from the repo root; there is no pytest config, so default
  discovery is relative to where you stand.
