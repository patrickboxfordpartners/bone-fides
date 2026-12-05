"""Backfill source image URLs into crawl/source_images.json: one fetch per
distinct source article. Idempotent — re-runs skip cached articles. The
registry is joined onto every edge by scripts/export_edges.py, so a run is
completed by re-exporting (see stamp())."""
import os, sys, json, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from src.cli import load_env
load_env(os.path.join(os.getcwd(), ".env"))
from src import dossier  # the local index over ui/edges.json
from src.images import fetch_image

CACHE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "crawl", "source_images.json")

def main(limit=None):
    es = dossier.make_client()
    cache = {}
    if os.path.exists(CACHE):
        with open(CACHE) as f:
            cache = json.load(f)

    # distinct articles + how many edges cite each
    r = es.search(body={"size": 0, "aggs": {
        "u": {"terms": {"field": "source_url.keyword", "size": 65536}}}})
    buckets = r["aggregations"]["u"]["buckets"]
    todo = [b["key"] for b in buckets if b["key"] not in cache]
    if limit:
        todo = todo[:limit]
    print(f"articles: {len(buckets)} total, {len(todo)} to fetch, {len(cache)} cached")

    hits = 0
    for i, url in enumerate(todo):
        img = fetch_image(url)
        cache[url] = img
        if img:
            hits += 1
        if (i + 1) % 25 == 0:
            with open(CACHE, "w") as f:
                json.dump(cache, f)
            print(f"[{i+1}/{len(todo)}] +{hits} images")
        time.sleep(0.3)  # polite crawl pace
    with open(CACHE, "w") as f:
        json.dump(cache, f)
    print(f"DONE: {hits} images of {len(todo)} fetched ({len(cache)} cached total)")

def stamp(es=None):
    """Images no longer go onto stored docs: the cache in
    crawl/source_images.json is the registry, and scripts/export_edges.py
    joins it onto every edge (store or graph source) when it writes
    ui/edges.json. Stamping is therefore a re-export."""
    if not os.path.exists(CACHE):
        print("no cache file")
        return
    with open(CACHE) as f:
        cache = json.load(f)
    stamped = {u: img for u, img in cache.items() if img}
    print(f"{len(stamped)} articles with images cached — "
          f"run scripts/export_edges.py to land them on the served corpus")

if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "stamp":
        stamp()
    else:
        main(int(sys.argv[1]) if len(sys.argv) > 1 else None)
