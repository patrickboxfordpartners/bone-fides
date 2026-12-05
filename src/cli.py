"""Bone Fides CLI: ingest the reading list, query lineage."""
import argparse, json, sys, os

def load_env(path=".env"):
    if os.path.exists(path):
        for line in open(path):
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, _, v = line.partition("=")
                v = v.strip()
                # `vercel env pull` quotes values; one matching layer comes off
                # so ELASTIC_ENDPOINT="https://..." becomes a usable URL.
                if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
                    v = v[1:-1]
                os.environ.setdefault(k.strip(), v)

def main(argv=None):
    load_env()
    p = argparse.ArgumentParser(prog="bone-fides")
    sub = p.add_subparsers(dest="cmd", required=True)
    p_ing = sub.add_parser("ingest", help="run the reading list through Mistral -> local corpus store")
    p_ing.add_argument("--url", action="append", help="specific URL(s) instead of the reading list")
    p_ing.add_argument("--urls-file", help="JSON list of URLs (e.g. crawl/seen_urls.json); skips URLs already in the store")
    p_ing.add_argument("--sleep", type=float, default=0.0, help="seconds between fetches (be polite)")
    p_q = sub.add_parser("ask", help="query the lineage index")
    p_q.add_argument("query")
    a = p.parse_args(argv)

    from src import corpus_store
    if a.cmd == "ingest":
        from mistralai.client.sdk import Mistral
        from src.pipeline import run_pipeline
        from src.es import build_edge_doc

        urls = a.url or None
        if a.urls_file:
            import json as _json
            with open(a.urls_file) as f:
                data = _json.load(f)
            urls = [u for u in (data if isinstance(data, list) else data.get("all", []))
                    if isinstance(u, str) and u.startswith("http")]
        if urls:
            done = corpus_store.done_urls()
            urls = [u for u in urls if u not in done]
            if not urls:
                print("every URL is already in the store; nothing to do")
                return
        client = Mistral(api_key=os.environ["MISTRAL_API_KEY"])
        edges = run_pipeline(urls=urls, mistral_client=client, sleep=a.sleep)
        docs = [build_edge_doc(e) for e in edges]
        inserted, skipped = corpus_store.ingest_docs(docs)
        stored, passing = corpus_store.counts()
        print(f"fetched {len(urls) if urls else 'the reading list'}; "
              f"{len(docs)} edges extracted, {inserted} new, {skipped} duplicates")
        print(f"store now holds {stored} edges ({passing} pass the display gate)")
        print("export the served corpus: python scripts/export_edges.py")
    else:
        import json as _json
        from src import dossier
        status, _, body = dossier.dispatch("/api/search", "q=" + __import__("urllib.parse").parse.quote(a.query), "cli")
        d = _json.loads(body)
        for row in d.get("lineage") or []:
            print(f"{row['person']} ({row.get('role') or ''}): {row.get('from_venue')} -> {row.get('to_venue')}")
            print(f"   evidence: {row.get('evidence','')}")
            print(f"   source: {row.get('source_url')}")
            print()
        if not d.get("lineage"):
            print("no lineage found")

if __name__ == "__main__":
    main()
