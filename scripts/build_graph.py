"""Build ui/graph.json, the committed graph file the showpiece views read.

Reads every move from the local corpus store (crawl/corpus.sqlite, written
by ingest via src/corpus_store.py) — or, when no store exists, from the
committed ui/edges.json — runs src.graph_build.build() and writes the file
through a temporary rename so a failed run cannot leave a half-written
graph behind. The ES cluster this once read from expired; it is no longer
a dependency.

The file is COMMITTED and ships in the function bundle, so a deploy never
depends on a live corpus service and the local demo and the deploy show the
same graph. Re-run after each corpus update (after the gate, if it changed):

    .venv/bin/python scripts/build_graph.py

    .venv/bin/python scripts/build_graph.py --check
        rebuild in memory and compare with the committed file, ignoring
        built_at; exit code 1 means the file is stale.

It follows the pattern of scripts/stamp_score_sample.py.
"""
import argparse
import datetime
import json
import os
import subprocess
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
from src.cli import load_env  # noqa: E402

load_env(os.path.join(BASE, ".env"))

OUT = os.path.join(BASE, "ui", "graph.json")
EDGES_JSON = os.path.join(BASE, "ui", "edges.json")


def load_edges():
    """The corpus: the local write store UNIONED with the committed served
    corpus, by move identity (store rows win — they are fresher).

    A partial recovery pass re-extracts only part of the archive; reading
    the store alone would shrink the graph to that fraction. The served
    corpus already contains the historical moves, so the union is the full
    record."""
    from src import corpus_store, dossier
    served = []
    has_store = corpus_store.exists()
    if not os.path.exists(EDGES_JSON) and not has_store:
        raise FileNotFoundError(
            f"no corpus source: neither {EDGES_JSON} nor crawl/corpus.sqlite exists")
    if os.path.exists(EDGES_JSON):
        with open(EDGES_JSON, encoding="utf-8") as f:
            data = json.load(f)
        served = data["docs"] if isinstance(data, dict) else data
    stored = corpus_store.all_docs() if has_store else []
    best = {}
    order = []
    for d in served + stored:  # stored last: fresher rows overwrite
        k = dossier._edge_key(d)
        if k not in best:
            order.append(k)
        best[k] = d
    return [best[k] for k in order]


def build_graph(edges):
    from src import graph_build
    with open(os.path.join(BASE, "ui", "venue_aliases.json"), encoding="utf-8") as f:
        alias_data = json.load(f)
    with open(os.path.join(BASE, "ui", "city_venues.json"), encoding="utf-8") as f:
        starred_rows = json.load(f)["venues"]
    try:
        from src.hoods import load_hood_maps
        hood_maps = load_hood_maps()
    except Exception:
        hood_maps = None
    g = graph_build.build(edges, starred_rows=starred_rows,
                          alias_data=alias_data, hood_maps=hood_maps)
    g["built_at"] = datetime.date.today().isoformat()
    return g


def write_identity_review(g, path):
    """Candidate identity groups (plan section 3): venue spellings that
    differ only by a parenthetical note, with the node key each spelling
    resolves to today, so the owner's rulings can be re-checked after each
    corpus update."""
    import re as _re
    from src import dossier as _D
    key_to_name = {k[0]: k[1] for k in g["kitchens"]}
    groups = {}
    for key, name, slug, stars, others in g["kitchens"]:
        for spelling in [name] + list(others):
            base = _re.sub(r"\s*\([^)]*\)\s*$", "", spelling).strip()
            if not base or base == spelling:
                continue
            groups.setdefault(_D.venue_key(base), []).append(
                {"spelling": spelling, "key": key})
    out = []
    for base_key, rows in sorted(groups.items()):
        # the bare name is itself a node when some kitchen carries that key;
        # include it, or a split (Daniel vs Daniel (Manhattan)) reads as one
        if base_key in key_to_name and not any(r["key"] == base_key
                                               for r in rows):
            rows = rows + [{"spelling": key_to_name[base_key] + " (bare name)",
                            "key": base_key}]
        keys = sorted({r["key"] for r in rows})
        out.append({"base_key": base_key,
                    "same_node": len(keys) == 1,
                    "spellings": sorted(r["spelling"] for r in rows)})
    with open(path, "w", encoding="utf-8") as f:
        json.dump(out, f, indent=1, ensure_ascii=False)
    return len(out)


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument("--check", action="store_true",
                   help="rebuild in memory and compare with the committed file")
    p.add_argument("--cards", action="store_true",
                   help="after writing the graph, refresh the per-tree share "
                        "cards: render changed kitchens with headless Chrome, "
                        "upload to the Blob store, rewrite ui/tree_cards.json")
    p.add_argument("--edges", help="cached edges file instead of the local corpus store")
    a = p.parse_args(argv)

    if a.edges:
        with open(a.edges, encoding="utf-8") as f:
            edges = json.load(f)
        if isinstance(edges, dict):  # ui/edges.json wraps docs
            edges = edges.get("docs") or []
    else:
        edges = load_edges()
    print(f"loaded {len(edges)} moves")
    g = build_graph(edges)

    s = g["summary"]
    print(f"kept {s['moves_kept']} moves, {s['hops']} hops, "
          f"{s['kitchens_linked']} linked kitchens "
          f"(largest set {s['largest_set']}), {s['people']} people")

    if a.check:
        with open(OUT, encoding="utf-8") as f:
            committed = json.load(f)
        fresh = {k: v for k, v in g.items() if k != "built_at"}
        old = {k: v for k, v in committed.items() if k != "built_at"}
        if fresh == old:
            print("ok: ui/graph.json is up to date")
            return 0
        print("STALE: ui/graph.json differs from a fresh build")
        return 1

    tmp = OUT + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(g, f, ensure_ascii=False, sort_keys=False, separators=(",", ":"))
        f.write("\n")
    os.replace(tmp, OUT)
    print(f"wrote {OUT} ({os.path.getsize(OUT)} bytes)")
    n_groups = write_identity_review(g, os.path.join(BASE, "crawl",
                                                      "graph_identity_review.json"))
    print(f"wrote crawl/graph_identity_review.json ({n_groups} candidate groups)")
    if a.cards:
        # the same run that changes the figures must refresh the cards that
        # state them (plan section 14). Incremental: only kitchens whose
        # name, reach or starred count changed re-render; the rest keep
        # their cards, and any that fail fall back to the brand card until
        # scripts/render_tree_cards.py runs again.
        print("refreshing share cards")
        r = subprocess.run([sys.executable,
                            os.path.join(BASE, "scripts",
                                         "render_tree_cards.py")], cwd=BASE)
        if r.returncode != 0:
            print("WARNING: share cards did not fully refresh; changed "
                  "kitchens fall back to the brand card until "
                  "scripts/render_tree_cards.py is re-run")
            return 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
