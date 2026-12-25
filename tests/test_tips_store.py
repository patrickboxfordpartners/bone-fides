"""Reader-tip storage on Vercel Blob (src/tips_store.py) and the /api/tip
route that uses it. Hermetic: injected urlopen fakes, no network.

The inbox is queue, not corpus — these tests lock the storage contract
(pathname shape, credential exchange, overwrite for triage) and that the
route reports an honest 503, never a silent loss or a fake 200, when the
store is down.
"""
import io
import json
import re
import os

import pytest

from src import dossier, tips_store


class _Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class FakeNet:
    """One urlopen for both the OIDC exchange and the Blob PUT."""

    def __init__(self, oidc_token="tok-blob", fail_put=False):
        self.calls = []
        self.oidc_token = oidc_token
        self.fail_put = fail_put

    def __call__(self, req, timeout=None):
        self.calls.append(req)
        url = req.full_url
        if url == tips_store.OIDC_EXCHANGE:
            return _Resp(json.dumps({"token": self.oidc_token}).encode())
        if url.startswith(tips_store.BLOB_API):
            if self.fail_put:
                raise OSError("blob store unavailable")
            body = json.loads(req.data.decode())
            return _Resp(json.dumps({"url": "https://blob.example/" + body.get("x", "u")}).encode())
        raise AssertionError(f"unexpected request {url}")

    def put_calls(self):
        return [c for c in self.calls if c.full_url.startswith(tips_store.BLOB_API)]


@pytest.fixture
def oidc_env(monkeypatch):
    monkeypatch.setenv("VERCEL_OIDC_TOKEN", "oidc-jwt")
    monkeypatch.delenv("TIPS_BLOB_TOKEN", raising=False)
    monkeypatch.delenv("VENUE_IMAGES_READ_WRITE_TOKEN", raising=False)
    monkeypatch.delenv("TIPS_BLOB_STORE_ID", raising=False)


def _doc(**kw):
    d = {"type": "wrong detail", "note": "n", "url": "", "ip": "1.2.3.4",
         "created_at": "2026-12-05T10:00:00+00:00", "status": "open"}
    d.update(kw)
    return d


def test_exchanges_oidc_token_then_puts_a_suffixed_tip(oidc_env):
    net = FakeNet()
    tips_store.store_tip(_doc(), urlopen=net)
    assert net.calls[0].full_url == tips_store.OIDC_EXCHANGE
    assert json.loads(net.calls[0].data) == {"token": "oidc-jwt", "aud": "blob"}
    (put,) = net.put_calls()
    pathname = re.search(r"pathname=([^&]+)", put.full_url).group(1)
    from urllib.parse import unquote
    pathname = unquote(pathname)
    assert re.fullmatch(r"tips/20261205T100000-?[0-9a-f]{8}\.json", pathname) or \
        re.fullmatch(r"tips/20261205T100000[0-9a-zA-Z:+-]*-[0-9a-f]{8}\.json", pathname), pathname
    assert put.get_header("X-add-random-suffix") == "1"
    assert put.get_header("X-allow-overwrite") == "1"
    assert put.get_header("X-vercel-blob-store-id") == tips_store.DEFAULT_STORE_ID
    assert put.get_header("Authorization") == "Bearer tok-blob"
    assert json.loads(put.data) == _doc()


def test_classic_token_skips_the_exchange(oidc_env, monkeypatch):
    monkeypatch.setenv("TIPS_BLOB_TOKEN", "vercel_blob_rw_x")
    net = FakeNet()
    tips_store.store_tip(_doc(), urlopen=net)
    assert [c for c in net.calls if c.full_url == tips_store.OIDC_EXCHANGE] == []
    assert net.put_calls()[0].get_header("Authorization") == "Bearer vercel_blob_rw_x"


def test_injected_store_token_is_used_as_bearer_without_exchange(oidc_env, monkeypatch):
    # The connected store injects this var; modern Blob tokens go as-is.
    monkeypatch.setenv("VENUE_IMAGES_READ_WRITE_TOKEN", "eyJ2IjoidjIiIn0")
    net = FakeNet()
    tips_store.store_tip(_doc(), urlopen=net)
    assert [c for c in net.calls if c.full_url == tips_store.OIDC_EXCHANGE] == []
    assert net.put_calls()[0].get_header("Authorization") == "Bearer eyJ2IjoidjIiIn0"


def test_missing_credentials_is_an_honest_error(monkeypatch):
    for var in ("VERCEL_OIDC_TOKEN", "TIPS_BLOB_TOKEN", "VENUE_IMAGES_READ_WRITE_TOKEN"):
        monkeypatch.delenv(var, raising=False)
    with pytest.raises(tips_store.TipStoreError):
        tips_store.store_tip(_doc())


def test_blob_failure_is_an_honest_error(oidc_env):
    with pytest.raises(tips_store.TipStoreError):
        tips_store.store_tip(_doc(), urlopen=FakeNet(fail_put=True))


def test_route_stores_a_valid_tip_and_returns_200(oidc_env, monkeypatch):
    seen = {}
    monkeypatch.setattr(tips_store, "store_tip", lambda doc: seen.update(doc) or "url")
    status, _, body = dossier.dispatch(
        "/api/tip", "", "9.9.9.9",
        json.dumps({"type": "wrong venue", "venue": "Nopa", "note": "it moved"}).encode())
    assert status == 200 and json.loads(body) == {"ok": True}
    assert seen["venue"] == "Nopa" and seen["status"] == "open"
    assert "ip" not in seen and seen["ip_hash"] == dossier._hash_ip("9.9.9.9")


def test_route_reports_503_when_the_store_fails(monkeypatch):
    def boom(doc):
        raise tips_store.TipStoreError("down")
    monkeypatch.setattr(tips_store, "store_tip", boom)
    monkeypatch.setattr("traceback.print_exc", lambda: None)
    status, _, body = dossier.dispatch(
        "/api/tip", "", "9.9.9.8",
        json.dumps({"type": "wrong venue", "note": "x"}).encode())
    assert status == 503
    assert "try again" in json.loads(body)["error"]


def test_route_still_swallows_the_honeypot(oidc_env, monkeypatch):
    called = []
    monkeypatch.setattr(tips_store, "store_tip", lambda doc: called.append(doc))
    status, _, _ = dossier.dispatch(
        "/api/tip", "", "9.9.9.7",
        json.dumps({"type": "wrong venue", "note": "x", "website": "bot"}).encode())
    assert status == 200 and called == []


def test_build_ships_the_store():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(root, "vercel-app", "build.sh")) as f:
        assert "src/tips_store.py" in f.read()
