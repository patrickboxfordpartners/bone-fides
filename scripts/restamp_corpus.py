"""Recompute the facet stamps on every stored edge (crawl/corpus.sqlite).

Replaces the two ES-era one-off stampers (stamp_role_buckets,
stamp_era_hoods): the store's docs are stamped at ingest by
build_edge_doc, but a change to a facet VOCABULARY (src/roles.py,
src/eras.py, src/hoods.py) needs every stored row restamped without paying
for extraction again. Idempotent: reruns produce the same stamps.

    .venv/bin/python scripts/restamp_corpus.py [--dry-run]
    .venv/bin/python scripts/restamp_corpus.py --json      # what changed

After a real run, re-export the served corpus: scripts/export_edges.py
"""
import argparse
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from src import corpus_store  # noqa: E402
from src.eras import era_bucket  # noqa: E402
from src.hoods import hood_for, load_hood_maps  # noqa: E402
from src.roles import role_bucket  # noqa: E402

FIELDS = ("role_bucket", "era_bucket", "venue_hoods")


def restamp_doc(doc, maps=None):
    """Return the doc's facet fields recomputed from its raw values."""
    hoods = []
    for v in (doc.get("from_venue"), doc.get("to_venue")):
        if not v:
            continue
        h = hood_for(v, maps)
        if h and h not in hoods:
            hoods.append(h)
    return {
        "role_bucket": role_bucket(doc.get("role")),
        "era_bucket": era_bucket(str(doc.get("year"))) if doc.get("year")
        else (era_bucket(doc.get("date")) if doc.get("date") else None),
        "venue_hoods": hoods,
    }


def main(argv=None):
    p = argparse.ArgumentParser(prog="restamp_corpus", description=__doc__)
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--json", action="store_true", help="print changed identities as JSON")
    a = p.parse_args(argv)

    if not corpus_store.exists():
        print("no corpus store: run an ingest first")
        return 1
    maps = load_hood_maps()
    conn = corpus_store.connect()
    changed, total = [], 0
    try:
        rows = conn.execute("SELECT edge_key, doc_json FROM edges").fetchall()
        for edge_key, doc_json in rows:
            total += 1
            doc = json.loads(doc_json)
            fresh = restamp_doc(doc, maps)
            if all(doc.get(f) == fresh[f] for f in FIELDS):
                continue
            changed.append(edge_key)
            if not a.dry_run:
                doc.update(fresh)
                conn.execute("UPDATE edges SET doc_json=? WHERE edge_key=?",
                             (json.dumps(doc, ensure_ascii=False), edge_key))
        if not a.dry_run:
            conn.commit()
    finally:
        conn.close()

    if a.json:
        print(json.dumps(changed, ensure_ascii=False))
    else:
        verb = "would restamp" if a.dry_run else "restamped"
        print(f"{verb} {len(changed)} of {total} edges")
        if changed and not a.dry_run:
            print("next: python scripts/export_edges.py")
    return 0


if __name__ == "__main__":
    sys.exit(main())
