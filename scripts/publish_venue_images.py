"""Publish downloaded venue photos to Vercel Blob and point the cache at them.

src/venue_images.py downloads photos into ui/venue-images/ (gitignored) and
records each as a relative "venue-images/<file>" url in crawl/venue_images.json.
This script uploads every referenced file once per distinct content (exact
duplicates share one blob) and rewrites those urls to the public Blob URLs.
Blobs are named by content hash, so a published URL always keeps its bytes:
a venue whose photo changes gets a new blob, never an overwrite of one that
other records may share.
Files no record references are skipped and listed.

Authentication: the store is OIDC-era — the connection-provisioned
VENUE_IMAGES_READ_WRITE_TOKEN is a platform credential, not a Blob REST
token, so this script mints a short-lived upload credential the same way
@vercel/oidc does: exchange the Vercel CLI's access token (auth.json) for a
project-scoped OIDC token, then send it with x-vercel-blob-store-id and the
current API version. Needs: `vercel login` once, and a linked project
(vercel-app/.vercel/project.json). A classic vercel_blob_rw_... token in
VENUE_IMAGES_READ_WRITE_TOKEN still works if one is ever provided.

Usage: .venv/bin/python scripts/publish_venue_images.py [--dry-run] [--verify]
"""
import argparse
import hashlib
import json
import mimetypes
import os
import sys
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
from src.cli import load_env  # noqa: E402

CACHE = os.path.join(BASE, "crawl", "venue_images.json")
IMG_DIR = os.path.join(BASE, "ui", "venue-images")
LOCAL_PREFIX = "venue-images/"
BLOB_API = "https://blob.vercel-storage.com"
# bone-fides-venue-images; the OIDC credential does not embed a store id, so
# the API needs it on every call. BLOB_STORE_ID overrides (harmless for a
# classic token, which carries its own).
DEFAULT_STORE_ID = "store_nC6N4Or2lZOdX2uo"
# @vercel/blob's BLOB_API_VERSION; 7 predates the OIDC credential model.
API_VERSION = "13"


def cli_auth_token(auth_path=None):
    """The Vercel CLI's access token, from the CLI's own auth config.

    Same file @vercel/oidc reads, same resolution order: the platform data
    dir for com.vercel.cli, then the legacy ~/.now.
    """
    home = os.path.expanduser("~")
    if sys.platform == "darwin":
        data_dirs = [os.path.join(home, "Library", "Application Support", "com.vercel.cli")]
    else:
        xdg = os.environ.get("XDG_DATA_HOME", os.path.join(home, ".local", "share"))
        data_dirs = [os.path.join(xdg, "com.vercel.cli")]
    for d in data_dirs + [os.path.join(home, ".now")]:
        p = auth_path or os.path.join(d, "auth.json")
        if os.path.exists(p):
            data = json.load(open(p))
            token = (data.get("token") or "").strip()
            if token:
                return token
    raise SystemExit(
        "No Vercel CLI credentials found (auth.json). Run `vercel login` once."
    )


def project_context(project_json=None):
    """projectId + teamId from the repo's linked project."""
    pj = project_json or os.path.join(BASE, "vercel-app", ".vercel", "project.json")
    if not os.path.exists(pj):
        raise SystemExit(
            "vercel-app/.vercel/project.json is missing — run `vercel link` in vercel-app/ once."
        )
    ctx = json.load(open(pj))
    return ctx["projectId"], ctx.get("orgId")


def mint_oidc_token(auth_path=None, project_json=None, urlopen=urllib.request.urlopen):
    """A short-lived Blob upload credential, minted the way @vercel/oidc does.

    POST api.vercel.com/v1/projects/<id>/token with the CLI access token;
    the response carries a project-scoped OIDC token the Blob API accepts
    alongside x-vercel-blob-store-id.
    """
    auth = cli_auth_token(auth_path)
    project, team = project_context(project_json)
    url = f"https://api.vercel.com/v1/projects/{project}/token?source=vercel-oidc-refresh"
    if team:
        url += f"&teamId={team}"
    req = urllib.request.Request(url, method="POST", headers={
        "Authorization": f"Bearer {auth}",
    })
    with urlopen(req, timeout=30) as r:
        data = json.load(r)
    token = (data or {}).get("token")
    if not token:
        raise SystemExit("OIDC token mint returned no token — is the CLI still logged in?")
    return token


def resolve_token(urlopen=urllib.request.urlopen):
    """A usable upload credential: a classic REST token if one is configured,
    otherwise a freshly minted OIDC token. The store's env var holds an
    OIDC-era platform credential that the Blob API rejects, so only a
    vercel_blob_rw_... value is trusted from the environment."""
    env_token = os.environ.get("VENUE_IMAGES_READ_WRITE_TOKEN", "")
    if env_token.startswith("vercel_blob_rw_"):
        return env_token
    return mint_oidc_token(urlopen=urlopen)


def upload(token, store_id, pathname, path):
    with open(path, "rb") as f:
        data = f.read()
    # The pathname travels as a QUERY PARAMETER, not in the URL path: the
    # path-in-URL form is the pre-OIDC contract and the API answers
    # "Invalid pathname" to every PUT made that way (caught live by the
    # tree-card render; @vercel/blob's put.ts is the reference contract).
    # Word-form header values, matching the SDK.
    req = urllib.request.Request(
        BLOB_API + "/?pathname=" + urllib.parse.quote(pathname, safe=""),
        data=data, method="PUT",
        headers={
            "Authorization": "Bearer " + token,
            "x-api-version": API_VERSION,
            "x-vercel-blob-store-id": store_id,
            "x-content-type": mimetypes.guess_type(path)[0] or "application/octet-stream",
            "x-add-random-suffix": "false",
            # content-addressed names: a re-upload carries identical bytes
            "x-allow-overwrite": "true",
            "x-cache-control-max-age": "31536000",
        })
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.load(r)["url"]


def verify_auth(token, store_id, urlopen=urllib.request.urlopen):
    """Prove the credential works with a read-only list call."""
    req = urllib.request.Request(
        BLOB_API + "?list=1&prefix=" + urllib.parse.quote(LOCAL_PREFIX) + "&maxkeys=1",
        headers={
            "Authorization": "Bearer " + token,
            "x-api-version": API_VERSION,
            "x-vercel-blob-store-id": store_id,
        },
        method="GET",
    )
    with urlopen(req, timeout=30) as r:
        r.read()
    return True


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--verify", action="store_true",
                    help="mint a credential and prove it against the store, then exit")
    args = ap.parse_args(argv)
    load_env(os.path.join(BASE, ".env"))

    if args.verify:
        # the one authenticated inspection path: mint + read-only probe
        token = resolve_token()
        store_id = os.environ.get("BLOB_STORE_ID", DEFAULT_STORE_ID)
        verify_auth(token, store_id)
        print("credential verified against the store")
        return 0

    cache = json.load(open(CACHE))
    pending = {k: v for k, v in cache.items()
               if isinstance(v, dict) and (v.get("url") or "").startswith(LOCAL_PREFIX)}
    by_hash, missing = {}, []
    for key, rec in pending.items():
        path = os.path.join(IMG_DIR, rec["url"][len(LOCAL_PREFIX):])
        if not os.path.exists(path):
            missing.append(rec["url"])
            continue
        digest = hashlib.sha256(open(path, "rb").read()).hexdigest()
        by_hash.setdefault(digest, {"path": path, "keys": []})["keys"].append(key)

    referenced = {rec["url"][len(LOCAL_PREFIX):] for rec in pending.values()}
    orphans = sorted(set(os.listdir(IMG_DIR)) - referenced) if os.path.isdir(IMG_DIR) else []
    print(f"{len(pending)} local urls, {len(by_hash)} distinct files, "
          f"{len(missing)} missing on disk, {len(orphans)} unreferenced files")
    if args.dry_run:
        # counting local files never needed credentials; keep it that way
        return 0

    token = resolve_token()
    store_id = os.environ.get("BLOB_STORE_ID", DEFAULT_STORE_ID)

    def publish(item):
        digest, group = item
        ext = os.path.splitext(group["path"])[1].lower()
        return group, upload(token, store_id, f"{LOCAL_PREFIX}{digest[:24]}{ext}", group["path"])

    with ThreadPoolExecutor(max_workers=8) as pool:
        for n, (group, url) in enumerate(pool.map(publish, by_hash.items()), 1):
            for key in group["keys"]:
                cache[key]["url"] = url
            if n % 100 == 0:
                print(f"  {n}/{len(by_hash)} uploaded")

    # write-then-rename: an interrupted save must not leave a truncated cache
    tmp = CACHE + ".tmp"
    with open(tmp, "w") as f:
        json.dump(cache, f, indent=1, sort_keys=True)  # same format src/venue_images.py writes
    os.replace(tmp, CACHE)
    print(f"published {len(by_hash)} files; missing: {missing}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
