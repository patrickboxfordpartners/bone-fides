"""Locks the publish-script auth rework and the load_env quote fix.

The store moved to OIDC-era credentials: the connection's env var is a
platform token the Blob API rejects, so the script now mints an upload
credential from the Vercel CLI's own auth config (the @vercel/oidc flow).
These tests pin: the mint request shape, the upload headers (current API
version + store-id header), token resolution order, and that load_env
survives the quotes `vercel env pull` writes.
"""
import importlib.util
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.cli import load_env  # noqa: E402

_spec = importlib.util.spec_from_file_location(
    "publish_venue_images",
    os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                 "scripts", "publish_venue_images.py"))
publish = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(publish)


# ── load_env quote handling ──────────────────────────────────────────

def test_load_env_strips_vercel_pull_quotes(tmp_path, monkeypatch):
    p = tmp_path / "env"
    p.write_text('QUOTED_ENDPOINT="https://es.example:9200"\nSINGLE=\'v\'\n')
    monkeypatch.delenv("QUOTED_ENDPOINT", raising=False)
    monkeypatch.delenv("SINGLE", raising=False)
    load_env(str(p))
    assert os.environ["QUOTED_ENDPOINT"] == "https://es.example:9200"
    assert os.environ["SINGLE"] == "v"


def test_load_env_keeps_unquoted_values(tmp_path, monkeypatch):
    p = tmp_path / "env"
    p.write_text("BARE=https://es.example:9200\n")
    monkeypatch.delenv("BARE", raising=False)
    load_env(str(p))
    assert os.environ["BARE"] == "https://es.example:9200"


def test_load_env_never_overrides_existing(tmp_path, monkeypatch):
    monkeypatch.setenv("TAKEN", "already-set")
    p = tmp_path / "env"
    p.write_text("TAKEN=\"from-file\"\n")
    load_env(str(p))
    assert os.environ["TAKEN"] == "already-set"


# ── credential minting (the @vercel/oidc flow, hermetic) ─────────────

def test_mint_request_shape(tmp_path):
    auth = tmp_path / "auth.json"
    auth.write_text(json.dumps({"token": "cli-token"}))
    pj = tmp_path / "project.json"
    pj.write_text(json.dumps({"projectId": "prj_x", "orgId": "team_y"}))

    class Resp:
        def __enter__(self):
            return self
        def __exit__(self, *a):
            return False
        def read(self):
            return json.dumps({"token": "minted-oidc", "expiry": 1}).encode()

    calls = []
    token = publish.mint_oidc_token(
        auth_path=str(auth), project_json=str(pj),
        urlopen=lambda req, timeout=None: (calls.append(req), Resp())[1])
    assert token == "minted-oidc"
    req = calls[0]
    assert req.full_url == ("https://api.vercel.com/v1/projects/prj_x/token"
                             "?source=vercel-oidc-refresh&teamId=team_y")
    assert req.headers["Authorization"] == "Bearer cli-token"


def test_mint_fails_without_cli_credentials(tmp_path, monkeypatch):
    monkeypatch.setattr(publish, "project_context",
                        lambda pj=None: ("prj_x", "team_y"))
    with pytest.raises(SystemExit, match="vercel login"):
        publish.mint_oidc_token(auth_path=str(tmp_path / "absent.json"))


# ── token resolution order ───────────────────────────────────────────

def test_resolve_prefers_classic_rest_token(monkeypatch):
    monkeypatch.setenv("VENUE_IMAGES_READ_WRITE_TOKEN", "vercel_blob_rw_classic")

    def must_not_mint(urlopen):
        raise AssertionError("a classic REST token must be used as-is")

    assert publish.resolve_token(urlopen=must_not_mint) == "vercel_blob_rw_classic"


def test_resolve_mints_when_env_holds_oidc_era_platform_credential(monkeypatch, tmp_path):
    monkeypatch.setenv("VENUE_IMAGES_READ_WRITE_TOKEN", "eyJ2IjoidjIiLCJjIj-platform")
    # CI has no Vercel CLI files: both credential readers must be patched, not
    # just the HTTP call, or the test exits with "No Vercel CLI credentials".
    monkeypatch.setattr(publish, "cli_auth_token", lambda auth_path=None: "cli-token")
    monkeypatch.setattr(publish, "project_context",
                        lambda project_json=None: ("prj_x", "team_y"))

    class Resp:
        def __enter__(self):
            return self
        def __exit__(self, *a):
            return False
        def read(self):
            return json.dumps({"token": "minted", "expiry": 1}).encode()

    token = publish.resolve_token(urlopen=lambda req, timeout=None: Resp())
    assert token == "minted"


# ── upload/verify protocol ───────────────────────────────────────────

def test_verify_auth_sends_store_id_and_current_version(monkeypatch):
    calls = []
    class Resp:
        def __enter__(self):
            return self
        def __exit__(self, *a):
            return False
        def read(self):
            return b"{}"
    publish.verify_auth("tok", "store_1", urlopen=lambda req, timeout=None:
                        (calls.append(req), Resp())[1])
    req = calls[0]
    assert req.full_url.startswith("https://blob.vercel-storage.com?list=1")
    # urllib title-cases header names
    assert req.headers["X-vercel-blob-store-id"] == "store_1"
    assert req.headers["X-api-version"] == "13"
    assert req.headers["Authorization"] == "Bearer tok"


def test_api_version_matches_current_blob_client():
    # @vercel/blob's BLOB_API_VERSION at the time of this rework; the old
    # script's 7 predates the OIDC credential model and the store rejects it.
    assert publish.API_VERSION == "13"


# ── dry-run needs no credentials ─────────────────────────────────────

def test_dry_run_counts_without_minting(monkeypatch, tmp_path, capsys):
    monkeypatch.delenv("VENUE_IMAGES_READ_WRITE_TOKEN", raising=False)

    def must_not_resolve(urlopen=None):
        raise AssertionError("dry run must not need credentials")

    monkeypatch.setattr(publish, "resolve_token", must_not_resolve)
    img = tmp_path / "imgs"
    img.mkdir()
    (img / "a.jpg").write_bytes(b"x")
    cache = tmp_path / "venue_images.json"
    cache.write_text('{"a": {"url": "venue-images/a.jpg"}}')
    monkeypatch.setattr(publish, "CACHE", str(cache))
    monkeypatch.setattr(publish, "IMG_DIR", str(img))
    assert publish.main(["--dry-run"]) == 0
    assert "1 local urls" in capsys.readouterr().out


# ── set_venue_blob_token upsert replaces whitespace-padded entries ──

_setter = importlib.util.spec_from_file_location(
    "set_venue_blob_token",
    os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                 "scripts", "set_venue_blob_token.py"))
setter = importlib.util.module_from_spec(_setter)
_setter.loader.exec_module(setter)


def test_upsert_replaces_exact_and_padded_entries(tmp_path, monkeypatch):
    env = tmp_path / ".env"
    env.write_text(
        "# comment stays\n"
        f"OTHER_KEY=1\n"
        f"  {setter.KEY} = old-value\n"
        f"{setter.KEY}=older\n")
    monkeypatch.setattr(setter, "ENV_PATH", str(env))
    setter.upsert_env("new-token")
    text = env.read_text()
    assert "new-token" in text
    assert "old-value" not in text and "older" not in text
    assert "OTHER_KEY=1" in text and "# comment stays" in text
    # exactly one entry for the key
    entries = [l for l in text.splitlines() if l.partition("=")[0].strip() == setter.KEY]
    assert entries == [f"{setter.KEY}=new-token"]
