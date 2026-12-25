# Test Matrix

39 files, 629 tests, all hermetic (no network, no real credentials;
env var NAMES may appear, values never).

## Running

```bash
make test        # or: .venv/bin/python -m pytest tests/
```

Run from the repo root. There is no pytest config — default discovery.
`tests/test_timeline.py` needs bun (fallback deno -> node) or its
behavioral tests silently skip while source-shape checks still run —
watch the skip count, not just the exit code. Never run with real
credentials.

## Files, what each locks

| File | Tests | Locks |
|------|-------|-------|
| test_venue_images.py | 105 | License-clean photography: DNS-layer mocks, official sites only, lookalike subdomains rejected, Squarespace assetUrl handling, logos never hero, norm folding |
| test_timeline.py | 31 | Real JS from explorer.html executed under bun/deno/node |
| test_search_provider.py | 29 | SEARCH_PROVIDER override wins, firecrawl preferred, failover + balance accounting |
| test_review_3330654.py | 20 | Every finding from the 2026-11-10 review pass (see 06_GOTCHAS) |
| test_method_page.py | 17 | Transparency page content on both twins |
| test_shared_core.py | 17 | The one shared core: adapters define no dossier logic, the Vercel adapter imports from a checkout, build.sh copies all assets, junk whole-token resolution, stats memoization via _STATS_CACHE / venue_key, coverage literals agree |
| test_eras_hoods.py | 13 | Era and hood vocabulary rules |
| test_serp_parsing.py | 12 | _unwrap / _real_url; HTML shells raise (and retry) |
| test_image_attribution.py | 10 | figcaption attribution to cited articles |
| test_review_ee1e.py | 10 | Citation semantics, parametrized over both twins |
| test_published_at.py | 10 | Both attribute orders, too-short values ignored, measure/read separation |
| test_dossier.py | 9 | Real server code without ES: noise pages don't score, recipe sentences aren't promotions, Dan/Danielle distinct, facet_empty reported |
| test_role_bucket.py | 9 | Role vocabulary vs BOTH twins (parametrized fixture) |
| test_venue_sites.py | 7 | Registry invariants (norm keys, closed/sited exclusivity) |
| test_es.py | 7 | Doc/settings construction, index-time stamps, semantic declared, role filter is post_filter |
| test_local_index.py | 17 | The file-backed index: every query shape dossier/es_query send, response shapes, AUTO fuzziness, composite paging, build.sh ships local_index.py + edges.json, and every committed corpus row passes the citation gate |
| test_tips.py | 7 | accept_tip: honeypot accepted-never-stored, caps, unknown type rejected |
| test_extract.py | 6 | Extraction gates |
| test_identity_gate.py | 5 | Collectives flagged and don't resolve |
| test_pipeline.py | 3 | Source-stamped edges, accumulation, survives a failed source |
| test_fetch.py | 2 | Fetch behavior |
| test_sources.py | 4 | Row-tolerant reading-list loading — malformed rows skip, never fatal |

| test_citation_gate.py | 15 | Widened gate: pattern hashes pinned, cue hash matches gate_stamp.json, labelled-sample families |
| test_graph_api.py | 20 | /api/tree, /api/connect, /api/ledger, /api/numbers, /api/nodes routing, cache headers, rate-limit buckets |
| test_graph_artifact.py | 9 | ui/graph.json integrity: every move passes the gate and names a person |
| test_graph_build.py | 14 | Graph builder: kitchens, hops, homonym flags, starred counts, bay-area anchors |
| test_graph.py | 12 | Graph read layer: resolve, tree, connect, ledger, nodes |
| test_booking_links.py | 12 | Verified booking pages only: exact-name rule, dossier/map links |
| test_venue_profile.py | 8 | Venue profile folds formatting but not branches; no lineage is not no restaurant |
| test_flagship_pages.py | 10 | Shared page chrome, nav, og:image, design invariants |
| test_explorer_ux.py | 8 | Explorer rail/UX behaviour |
| test_tree_cards.py | 8 | Share-card page, figures, fingerprint, domain |
| test_build_graph.py | 4 | build_graph CLI check/write behaviour |
| test_corpus_store.py | 8 | SQLite write store: idempotent ingest, resume ledger, counts |
| test_tips_store.py | 7 | Blob tip writes: credential precedence, headers, random suffix |
| test_recover_corpus.py | 6 | Recovery runner parsing, budget accounting |
| test_restamp.py | 4 | Restamp corpus facet backfill |
| test_publish_venue_images.py | 8 | Blob publish script |
| test_chrome.py | 5 | Headless Chrome helper |

## Hermetic categories

- Pure-function tests over the vocabularies and normalizers
- Monkeypatched-network tests (provider chain, fetch, SERP)
- importlib twin tests: execute real server code with ES stubbed out
- AST / source-inspection tests (twin parity, coverage literals)
- Subprocess / tempdir tests (timeline JS under bun/deno/node)

## When you change something, expect to touch

| You changed | Expect to update |
|-------------|------------------|
| Either server's request handling | test_shared_core, test_dossier, test_method_page, test_review_ee1e |
| A facet vocabulary (roles/eras/hoods) | that vocabulary's tests, test_role_bucket, and the parametrized twin tests |
| The served corpus (ui/edges.json) or local_index query shapes | test_local_index FIRST — it locks the request/response contract |
| Venue identity / aliasing | test_identity_gate (collectives), norm-folding cases in test_venue_images, hood precedence in test_eras_hoods |
| The citation or probe gates | test_review_3330654 FIRST — it locks current behavior |
| Photo discovery | test_venue_images (105 tests — the largest file) |
| Tips | test_tips |
| build.sh / bundle contents | test_shared_core's asset-copy checks |
