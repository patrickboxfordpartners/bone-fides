# Gotchas

Read the sections touching your change before you edit. Every item here
has already bitten this repo once.

## The twins

- Every server change lands in BOTH `ui/server.py` and
  `vercel-app/api/search.py`, then `vercel-app/build.sh`, then
  `tests/test_twin_parity.py`. Change one twin and you ship a bug to
  exactly one runtime. Historical drift: prod returned `source_image`
  while the local twin lacked it.
- `vercel-app/api/` layout trap: root-level globs like `vercel-app/*.py`
  miss `vercel-app/api/search.py`.
- Vercel's filesystem is read-only. `build.sh` must copy EVERY ui/ asset
  the pages reference — the landing page's stats block once drifted
  because an asset didn't make the bundle.
- Facet params arrive plus-encoded: decode with `unquote_plus`, not
  `unquote` (the local twin once silently dropped plus-encoded facet
  params).
- Allowed divergences between the twins are documented inside
  tests/test_twin_parity.py. If you need a new one, add it there.

## Elasticsearch

- Facets are a post_filter over the RRF window because this ES version
  rejects sparse_vector nested in bool. A size=0 window collects NOTHING
  for post_filter to gate — probes need a real, deep window.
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
- The dirty working tree (~110 modified tracked files, ~370 untracked
  ui/venue-images/*, modified data_venue_images.json) is deliberate.
  Don't clean, revert, or "tidy" it.
- `tests/test_timeline.py` needs bun (fallback deno -> node) or its
  behavioral tests SILENTLY SKIP while source-shape checks still pass —
  watch the skip count, not just the green.
- Run tests from the repo root; there is no pytest config, so default
  discovery is relative to where you stand.
