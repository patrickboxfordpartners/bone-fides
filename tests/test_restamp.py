"""The corpus restamper (scripts/restamp_corpus.py).

Vocabulary changes must restamp every stored edge without paying for
re-extraction. Locks: recomputation from raw values, idempotence, the
dry-run/json reports, and that store-path export joins the image registry.
"""
import importlib
import json
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from src import corpus_store

restamp = importlib.import_module("scripts.restamp_corpus")
export_edges = importlib.import_module("scripts.export_edges")


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setenv("CORPUS_DB", str(tmp_path / "corpus.sqlite"))
    return corpus_store


def test_restamp_recomputes_from_raw_values(store):
    from src.roles import role_bucket
    from src.eras import era_bucket
    doc = {"person": "A Chef", "from_venue": "Nopa", "to_venue": "Zuni Cafe",
           "role": "pastry chef", "date": "June 2014", "year": 2014,
           "action": "JOINED", "source_url": "https://x/1",
           "evidence": "She cooked at Nopa before Zuni Cafe.", "confidence": "high"}
    store.ingest_docs([dict(doc, role_bucket="WRONG", era_bucket=None, venue_hoods=[])])
    restamp.main([])
    (doc2,) = store.all_docs()
    assert doc2["role_bucket"] == role_bucket("pastry chef")
    assert doc2["era_bucket"] == era_bucket("2014")
    assert doc2["venue_hoods"]  # Nopa/Zuni are SF kitchens in the city file


def test_restamp_is_idempotent(store):
    doc = {"person": "A Chef", "from_venue": "Nopa", "to_venue": "Zuni Cafe",
           "role": "chef", "date": "2014", "year": 2014, "action": "JOINED",
           "source_url": "https://x/1", "evidence": "She cooked at Nopa.",
           "confidence": "high"}
    store.ingest_docs([doc])
    assert restamp.main([]) == 0
    before = store.all_docs()
    assert restamp.main([]) == 0
    assert store.all_docs() == before


def test_dry_run_changes_nothing(store):
    doc = {"person": "A Chef", "from_venue": None, "to_venue": "Zuni Cafe",
           "role": "chef", "action": "JOINED", "source_url": "https://x/1",
           "evidence": "She cooked at Zuni.", "confidence": "high",
           "role_bucket": "STALE"}
    store.ingest_docs([doc])
    restamp.main(["--dry-run"])
    (after,) = store.all_docs()
    assert after["role_bucket"] == "STALE"  # untouched


def test_store_export_joins_the_image_registry(store, tmp_path, monkeypatch):
    from src.es import build_edge_doc
    raw = {"person": "A Chef", "to_venue": "Zuni Cafe", "role": "chef",
           "action": "JOINED", "source_url": "https://x/1",
           "evidence": "She cooked at Zuni.", "confidence": "high"}
    store.ingest_docs([build_edge_doc(raw)])
    reg = tmp_path / "source_images.json"
    reg.write_text(json.dumps({"https://x/1": "https://img/1.jpg"}))
    monkeypatch.setattr(export_edges, "SOURCE_IMAGES", str(reg))
    out = tmp_path / "edges.json"
    monkeypatch.setattr(export_edges, "OUT", str(out))
    export_edges.main()
    (doc,) = json.load(open(out))["docs"]
    assert doc["source_image"] == "https://img/1.jpg"
