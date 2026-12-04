# Domain Model

## The edge is the only real entity

A "bone fide" is a cited career move: this person, at this venue, made
this move (joined / departed / promoted / other), on this date if stated,
per this source article. People and venues are just names attached to
edges; there is no person table and no venue table. The citation gate —
`citation_supported` plus `evidence_in_article` — is the product. Weaken
it and the corpus becomes unsourced gossip.

## Extraction schema (Mistral, strict json_schema)

Fields on each extracted edge:

- `person` (required) — free text
- `from_venue` (required) — string or null
- `to_venue` — string or null
- `role` (required) — free text; raw values are messy (3,034 "chef",
  349 "Chef", 635 "executive chef", 310 "chef-owner")
- `action` — enum: JOINED / DEPARTED / PROMOTED / OTHER
- `mentor` — set when the article names a mentor relation
- `date` — loose string ("2015", "January", "1970s"); never a guess
- `evidence` (required) — the quoted article text supporting the edge
- `confidence` (required) — enum: high / medium / low

System prompt rule, verbatim: "Every edge must be explicitly stated in
the article. Never infer."

`parse_extraction` drops any edge with no person, no venue, low
confidence, or empty evidence. Failed sources are skipped; the pipeline
survives. Each surviving edge is tagged with `source_url`.

## Index-time stamps (build_edge_doc)

Every edge doc gains: `role_bucket`, `era_bucket`, `venue_hoods`,
`source_url`, `source`, `published_at` (raw keyword), `year` (int),
`source_image`, and `semantic` (server-side embedding).

## Facet vocabularies

**role** (`src/roles.py`) — {chef, executive chef, pastry, sous, owner,
bartender, other}. Priority: sous -> pastry -> exec+chef -> chef ->
bartender -> owner. Domain beats seniority ("pastry chef" is pastry, not
chef). No substring guessing.

**era** (`src/eras.py`) — {pre-1990, 1990s, 2000s, 2010s, 2020s}.
Word-boundary year extraction; optional trailing "s" ("1970s" -> pre-1990);
ranges anchor on the FIRST year (arrival era); relative dates
("recently") and "2015ish" never yield a bucket; 1900-2026 sanity gate.

**hood** (`src/hoods.py`) — DPH `analysis_neighborhood` via
`ui/city_venues.json` plus a curated `CLOSED_SF` map (~46 venues, every
curated hood verified against the city file's own block-level labels).
Precedence: lineage flagship row (shortest name per lineage key — the
same row the map pins) -> exact permit row -> majority-vote permit rows
-> unambiguous token-prefix -> CLOSED_SF normalization. Out-of-city
parentheticals short-circuit to curated-only: nothing invents an SF hood
for Chez Panisse.

## Corpus reality (probed 2026-11-10)

- 9,312 edges / 3,113 people / 8,155 city venues / 2,219 cited sources
- date on 1,454 edges (15.6%); 1,166 carry a citable year
- after backfill: 12% of edges carry an era, 43% carry a hood

## People and venues

- Homonyms are flagged "possibly two people" and NEVER merged.
- Collectives ("the Roca brothers") are flagged and do not resolve as
  queries.
- Venue names fold (NFKD, quote/dash normalization, parenthetical
  addresses dropped, leading "The" only when something follows), then
  human rulings in `ui/venue_aliases.json` (95 groups) apply on top.
- Non-SF venues (Gramercy Tavern, French Laundry) are normal graph
  nodes (~540 edges touch them) and never get SF hoods.

## Tips (the corrections layer)

`POST /api/tip` (singular). Doc shape:
`{query, context_edge_id?, venue?, chef?, type, url?, note, ip,
created_at, status: "open"}`. Types: wrong person / wrong venue /
wrong detail / add a move / add a source. Source URL required for
add-a-move and add-a-source; note <= 500 chars. Honeypot field: filled
means silently accepted and dropped. Rate limit: `allow_request` bucket
"tips", 5/hour/IP. Stored in ES index `bone-fides-tips`. Tips are NEVER
auto-ingested; triage is manual via `scripts/review_tips.py` (list open,
mark resolved/rejected/ingested).

## Sources and pedigree

Pedigree by publication: SF Chronicle x12 > SFGate x8 > Eater x6.
Corroboration scoring saturates at 5 sources; lineage depth at 12.
`/method` states it plainly: the score measures documentation, not
quality.
