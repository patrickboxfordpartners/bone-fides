"""Reader-tip storage on Vercel Blob (stdlib only: this ships to the function).

Tips were stored in an Elasticsearch index that no longer exists. Vercel's
function filesystem is read-only, so the store is Blob: each accepted tip is
one small JSON file under tips/<created_at>-<random>.json, which
scripts/review_tips.py lists and re-writes to mark triage status.

Credential: on Vercel the function exchanges its own VERCEL_OIDC_TOKEN for a
short-lived Blob token at https://oidc.vercel.com/~token (audience "blob") —
the same exchange @vercel/oidc performs. Locally nothing is stored unless a
classic vercel_blob_rw_... token is configured (TIPS_BLOB_TOKEN); tests
inject their own urlopen.

Privacy note: by default the store is the venue-images store, which is
public-read, so tip pathnames carry a random suffix and are never
enumerable. The doc carries only a salted, truncated hash of the submitter
IP (dossier._hash_ip) for abuse triage — never the raw address. To keep
tips in a private store, point TIPS_BLOB_STORE_ID at one (the store id is
read from the env; see _store_id).
"""
import json
import os
import urllib.parse
import urllib.request

BLOB_API = "https://blob.vercel-storage.com"
# @vercel/blob's BLOB_API_VERSION; 7 predates the OIDC credential model.
API_VERSION = "13"
OIDC_EXCHANGE = "https://oidc.vercel.com/~token"
# bone-fides-venue-images; the OIDC credential does not embed a store id.
DEFAULT_STORE_ID = "store_nC6N4Or2lZOdX2uo"
PREFIX = "tips/"


class TipStoreError(RuntimeError):
    """The tip could not be stored. The route turns this into an honest 503."""


def _store_id():
    return os.environ.get("TIPS_BLOB_STORE_ID") or os.environ.get(
        "BLOB_STORE_ID") or DEFAULT_STORE_ID


def _token(urlopen):
    """A Blob upload credential, in precedence order:

    1. TIPS_BLOB_TOKEN — an explicit classic token (local runs, overrides).
    2. VENUE_IMAGES_READ_WRITE_TOKEN — injected by the connected store; modern
       Blob tokens travel as `Bearer` as-is.
    3. A VERCEL_OIDC_TOKEN exchange at oidc.vercel.com/~token (audience
       "blob") — the @vercel/oidc contract, when the platform exposes OIDC.
    """
    classic = os.environ.get("TIPS_BLOB_TOKEN", "")
    if classic.startswith("vercel_blob_rw_"):
        return classic
    store_token = os.environ.get("VENUE_IMAGES_READ_WRITE_TOKEN", "")
    if store_token:
        return store_token
    oidc = os.environ.get("VERCEL_OIDC_TOKEN", "")
    if not oidc:
        raise TipStoreError("no Blob credential: TIPS_BLOB_TOKEN, "
                            "VENUE_IMAGES_READ_WRITE_TOKEN and "
                            "VERCEL_OIDC_TOKEN are all unset")
    req = urllib.request.Request(
        OIDC_EXCHANGE,
        data=json.dumps({"token": oidc, "aud": "blob"}).encode(),
        method="POST", headers={"Content-Type": "application/json"})
    try:
        with urlopen(req, timeout=10) as r:
            token = (json.load(r) or {}).get("token")
    except Exception as err:
        raise TipStoreError(f"OIDC exchange failed: {err}") from err
    if not token:
        raise TipStoreError("OIDC exchange returned no token")
    return token


def put(pathname, doc, urlopen=urllib.request.urlopen, random_suffix=False):
    """Write one tip doc at `pathname`. The first write asks for a random
    suffix (nothing enumerable); the review script re-writes the same
    returned pathname with the suffix off."""
    token = _token(urlopen)
    req = urllib.request.Request(
        BLOB_API + "/?pathname=" + urllib.parse.quote(pathname, safe=""),
        data=json.dumps(doc, ensure_ascii=False).encode(),
        method="PUT",
        headers={
            "Authorization": "Bearer " + token,
            "x-api-version": API_VERSION,
            "x-vercel-blob-store-id": _store_id(),
            "x-content-type": "application/json",
            # Boolean headers are "1"/"0" in the Blob API contract
            # (@vercel/blob put.ts) — "true"/"false" are ignored, which made
            # the triage rewrite answer "blob already exists".
            "x-add-random-suffix": "1" if random_suffix else "0",
            "x-allow-overwrite": "1",
            "x-cache-control-max-age": "60",
        })
    try:
        with urlopen(req, timeout=15) as r:
            return json.load(r).get("url", "")
    except Exception as err:
        raise TipStoreError(f"Blob PUT failed: {err}") from err


def store_tip(doc, urlopen=urllib.request.urlopen):
    """Persist one validated tip doc; returns the blob URL."""
    if not doc.get("created_at"):
        raise TipStoreError("tip has no created_at")
    stamp = doc["created_at"].replace(":", "").replace("-", "")[:20]
    return put(f"{PREFIX}{stamp}-{os.urandom(4).hex()}.json", doc,
               urlopen=urlopen, random_suffix=True)
