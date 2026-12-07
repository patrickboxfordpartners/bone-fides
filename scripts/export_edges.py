"""Rebuild the lineage corpus from the committed graph into ui/edges.json.

Why this exists: the Elasticsearch trial cluster that held bone-fides-edges
expired (its hostname is NXDOMAIN), and ui/graph.json is the only surviving
copy of the cited moves. This script turns every graph move row back into a
flat, citation-bearing edge document shaped like src/es.py:build_edge_doc's
output, so src/local_index.py can serve the same /api/* contract from a
committed file instead of a hosted cluster.

What a graph row keeps (src/graph_build.py, "pass 4"):
  [person_slug, from_kitchen_idx, to_kitchen_idx, role, year, outlet_tier,
   source_url, evidence, mentor, confidence, action, quote_score,
   citation_reason]

What it does not keep, and how this script answers each gap honestly:
  - the raw venue spelling: kitchens carry [key, display, slug, stars,
    other_spellings]; we pick the spelling the move's own quote uses, so
    the citation gate re-reads the same words it read at build time, and
    fall back to the display name;
  - the raw `date` string: gone. `year` survives on dated moves, so `date`
    carries that year and era_bucket is recomputed from it. Moves dated only
    in prose ("the 1970s") lose their date rather than gain a guessed one;
  - venue_hoods / role_bucket: recomputed with the same functions the
    indexer used (src.hoods, src.roles);
  - source_image: rejoined from crawl/source_images.json by URL;
  - published_at: the graph recorded 0 such dates, so it stays null.

Moves the graph dropped (failed the citation gate, unnamed person or
kitchen, same-brand relocations) were never displayed and are not
recreated. Run from the repo root:

    .venv/bin/python -m scripts.export_edges
"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from src import dossier  # noqa: E402
from src.eras import era_bucket  # noqa: E402
from src.hoods import hood_for, load_hood_maps  # noqa: E402
from src.roles import role_bucket  # noqa: E402
from src.venue_aliases import identity as venue_identity  # noqa: E402

GRAPH = os.path.join(ROOT, "ui", "graph.json")
SOURCE_IMAGES = os.path.join(ROOT, "crawl", "source_images.json")
OUT = os.path.join(ROOT, "ui", "edges.json")


def _spelling(kitchen, evidence):
    """The kitchen spelling this move's quote uses, else its display name."""
    if kitchen is None:
        return None
    display, others = kitchen[1], kitchen[4] or []
    words = dossier._quote_words(evidence)
    for name in [display, *others]:
        if dossier._words_name_venue(words, (name,)):
            return name
    return display


def _hoods(from_venue, to_venue, maps):
    out = []
    for v in (from_venue, to_venue):
        if not v:
            continue
        h = hood_for(v, maps)
        if h and h not in out:
            out.append(h)
    return out


def build_docs(graph, source_images, maps):
    people = {slug: name for slug, name, *_ in graph["people"]}
    kitchens = graph["kitchens"]
    docs = []
    for row in graph["moves"]:
        (p, fi, ti, role, year, tier, url, evidence, mentor, confidence,
         action, _quote_score, _reason) = row
        person = people[p]
        fv = _spelling(kitchens[fi], evidence) if fi >= 0 else None
        tv = _spelling(kitchens[ti], evidence) if ti >= 0 else None
        venue_bits = [v for v in (fv, tv) if v]
        docs.append({
            "person": person,
            "person_text": person,
            "from_venue": fv,
            "to_venue": tv,
            "from_venue_key": venue_identity(fv),
            "to_venue_key": venue_identity(tv),
            "venue_text": " ".join(venue_bits) if venue_bits else (role or ""),
            "role": role or None,
            "role_bucket": role_bucket(role),
            "era_bucket": era_bucket(str(year)) if year else None,
            "year": year,
            "venue_hoods": _hoods(fv, tv, maps),
            "action": action or None,
            "mentor": mentor,
            # the raw date text is gone; its citable year is what survived,
            # and it is what era_bucket/year were derived from in the first
            # place. Undated moves stay undated.
            "date": str(year) if year else None,
            "evidence": evidence,
            "confidence": confidence,
            "source_url": url,
            "source": tier if tier != "other" else None,
            "source_image": source_images.get(url),
            "published_at": None,
        })
    return docs


def _richness(doc):
    """Which of two same-identity rows to keep: the one carrying more
    citable detail (a date, a year, a mentor, an image)."""
    return sum(bool(doc.get(f)) for f in
               ("date", "year", "mentor", "source_image", "role", "confidence"))


def dedupe_docs(docs):
    """Collapse rows with the same move identity (dossier._edge_key) to one.

    The ES era had no unique key: re-ingesting an article could land the
    same move twice, sometimes with divergent fields (different mentor,
    different date). The store blocks new duplicates; the export collapses
    the historical ones, keeping the richest row per identity."""
    best = {}
    order = []
    for d in docs:
        k = dossier._edge_key(d)
        if k not in best:
            best[k] = d
            order.append(k)
        elif _richness(d) > _richness(best[k]):
            best[k] = d
    return [best[k] for k in order]


def main(force=False):
    # Two sources, in order: the local write store (crawl/corpus.sqlite, the
    # landing spot for any future ingest) if it exists, else today's rebuild
    # from the committed graph (the only surviving copy from the ES era).
    from src import corpus_store
    if corpus_store.exists():
        docs = corpus_store.all_docs()
        provenance = "crawl/corpus.sqlite"
        built_at = None
        # build_edge_doc does not carry source_image (it is discovery-layer
        # state, not extraction state); join the committed registry the same
        # way the graph path does so thumbnails survive the store switch.
        try:
            with open(SOURCE_IMAGES) as f:
                source_images = json.load(f)
        except FileNotFoundError:
            source_images = {}
        for d in docs:
            d["source_image"] = d.get("source_image") or source_images.get(d.get("source_url"))
    else:
        with open(GRAPH) as f:
            graph = json.load(f)
        try:
            with open(SOURCE_IMAGES) as f:
                source_images = json.load(f)
        except FileNotFoundError:
            source_images = {}
        docs = build_docs(graph, source_images, load_hood_maps())
        provenance = "ui/graph.json"
        built_at = graph.get("built_at")
    raw = len(docs)
    docs = dedupe_docs(docs)
    passing = sum(1 for d in docs if dossier.citation_reason(d))
    # History is additive: a recovery pass may re-extract only part of the
    # archive and yield fewer rows than the served corpus already holds.
    # Union the fresh source with the existing served file by move
    # identity (richest row wins), so a partial or divergent re-run can
    # only ever grow the corpus. --force is for deliberate shrinks only.
    if not force and os.path.exists(OUT):
        try:
            with open(OUT) as f:
                previous = json.load(f).get("docs") or []
        except Exception:
            previous = []
        if previous:
            docs = dedupe_docs(previous + docs)
            passing = sum(1 for d in docs if dossier.citation_reason(d))

    # A half-populated store (an ingest or recovery mid-run) must never
    # shrink the served corpus: refuse to write fewer moves than the file
    # already holds, unless --force says this shrink is intentional.
    if os.path.exists(OUT):
        try:
            with open(OUT) as f:
                have = len(json.load(f).get("docs") or [])
        except Exception:
            have = 0
        if docs and len(docs) < have and not force:
            raise SystemExit(
                f"refusing to write {len(docs)} edges over {have} — the "
                f"corpus source looks incomplete. Use --force to override.")
    with open(OUT, "w") as f:
        json.dump({"v": 1, "built_from": provenance,
                   "graph_built_at": built_at,
                   "docs": docs}, f, ensure_ascii=False, separators=(",", ":"))
    print(f"wrote {len(docs)} edges to {os.path.relpath(OUT, ROOT)} "
          f"({raw - len(docs)} duplicate identities collapsed); "
          f"{passing} pass the citation gate")


if __name__ == "__main__":
    main(force="--force" in sys.argv[1:])
