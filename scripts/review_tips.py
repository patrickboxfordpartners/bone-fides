"""Triage the reader-tip inbox (tips/ in Vercel Blob).

Tips are queue, not corpus: nothing enters the lineage corpus until a human
accepts it here and runs the normal ingest discipline on the source (same
extraction + citation gate as a manual scrape run).

Tips live as small JSON blobs written by the Vercel function
(src/tips_store.py). This script reads and rewrites them from your machine
using the Vercel CLI's credential, the same mint scripts/publish_venue_images.py
uses; nothing here runs in production.

Usage:
  python scripts/review_tips.py list [--status open|resolved|rejected|ingested] [--type ...]
  python scripts/review_tips.py show <pathname>
  python scripts/review_tips.py set <pathname> <resolved|rejected|ingested> [--note ...]
"""
import argparse, json, os, sys, urllib.parse, urllib.request
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # repo root, for src.*
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # sibling scripts

from publish_venue_images import BLOB_API, API_VERSION, DEFAULT_STORE_ID, mint_oidc_token

STATUSES = ("open", "resolved", "rejected", "ingested")
PREFIX = "tips/"


def _headers(token):
    return {"Authorization": "Bearer " + token,
            "x-api-version": API_VERSION,
            "x-vercel-blob-store-id": DEFAULT_STORE_ID}


def list_tips(urlopen=urllib.request.urlopen):
    """Every tip blob, oldest first, paginated by cursor."""
    token = mint_oidc_token(urlopen=urlopen)
    out, cursor = [], None
    while True:
        qs = {"list": "1", "prefix": PREFIX, "limit": "1000"}
        if cursor:
            qs["cursor"] = cursor
        req = urllib.request.Request(
            BLOB_API + "?" + urllib.parse.urlencode(qs), headers=_headers(token))
        with urlopen(req, timeout=30) as r:
            data = json.load(r)
        out += data.get("blobs") or []
        cursor = data.get("cursor")
        if not cursor or not data.get("hasMore"):
            break
    return sorted(out, key=lambda b: b.get("pathname", ""))


def read_tip(blob_url, urlopen=urllib.request.urlopen):
    with urlopen(urllib.request.Request(blob_url), timeout=15) as r:
        return json.load(r)


def write_tip(pathname, doc, urlopen=urllib.request.urlopen):
    """Overwrite the tip blob in place (same pathname, no new suffix)."""
    token = mint_oidc_token(urlopen=urlopen)
    req = urllib.request.Request(
        BLOB_API + "/?pathname=" + urllib.parse.quote(pathname, safe=""),
        data=json.dumps(doc, ensure_ascii=False).encode(), method="PUT",
        headers={**_headers(token), "x-content-type": "application/json",
                 "x-add-random-suffix": "false", "x-allow-overwrite": "true",
                 "x-cache-control-max-age": "60"})
    with urlopen(req, timeout=15) as r:
        return json.load(r).get("url", "")


def main(argv=None):
    p = argparse.ArgumentParser(prog="review_tips", description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    p_list = sub.add_parser("list", help="list tips")
    p_list.add_argument("--status", default="open", choices=STATUSES + ("all",))
    p_list.add_argument("--type", default=None)
    p_show = sub.add_parser("show", help="one tip, full fields")
    p_show.add_argument("pathname")
    p_set = sub.add_parser("set", help="update a tip's status")
    p_set.add_argument("pathname")
    p_set.add_argument("status", choices=STATUSES)
    p_set.add_argument("--note", default=None, help="triage note (why)")
    a = p.parse_args(argv)

    blobs = list_tips()
    if a.cmd == "list":
        shown = 0
        for b in blobs:
            doc = read_tip(b["url"])
            if a.status != "all" and doc.get("status") != a.status:
                continue
            if a.type and doc.get("type") != a.type:
                continue
            shown += 1
            print(f"{b['pathname']}  {doc.get('type')}  {(doc.get('created_at') or '')[:10]}")
            for key in ("person", "venue", "query", "url", "note"):
                if doc.get(key):
                    print(f"    {key + ':':7s} {doc[key]}")
            print()
        print(f"{shown} tip(s) [{a.status}]")
    elif a.cmd == "show":
        match = [b for b in blobs if b["pathname"] == a.pathname]
        if not match:
            raise SystemExit(f"no tip at {a.pathname}")
        print(json.dumps(read_tip(match[0]["url"]), indent=2, ensure_ascii=False))
    elif a.cmd == "set":
        match = [b for b in blobs if b["pathname"] == a.pathname]
        if not match:
            raise SystemExit(f"no tip at {a.pathname}")
        doc = read_tip(match[0]["url"])
        doc["status"] = a.status
        if a.note:
            doc["triage_note"] = a.note
        write_tip(a.pathname, doc)
        print(f"{a.pathname} -> {a.status}")


if __name__ == "__main__":
    main()
