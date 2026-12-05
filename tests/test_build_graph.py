"""scripts/build_graph.py reads the local corpus, never a live service.

The ES era had this script page through the cluster; the rebuild must now
work from crawl/corpus.sqlite (preferred) or the committed ui/edges.json.
Hermetic: temp files only.
"""
import importlib
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from src import corpus_store

build_graph = importlib.import_module("scripts.build_graph")


def _doc(person, tv):
    return {"person": person, "from_venue": None, "to_venue": tv,
            "role": "chef", "action": "JOINED", "source_url": "https://x/1",
            "evidence": f"{person} cooked at {tv}."}


def test_prefers_the_local_store(tmp_path, monkeypatch):
    monkeypatch.setenv("CORPUS_DB", str(tmp_path / "corpus.sqlite"))
    monkeypatch.setattr(build_graph, "EDGES_JSON", str(tmp_path / "missing.json"))
    corpus_store.ingest_docs([_doc("A Person", "Nopa")])
    edges = build_graph.load_edges()
    assert [e["person"] for e in edges] == ["A Person"]


def test_falls_back_to_committed_edges_json(tmp_path, monkeypatch):
    monkeypatch.setenv("CORPUS_DB", str(tmp_path / "no_store.sqlite"))
    path = tmp_path / "edges.json"
    path.write_text(json.dumps({"v": 1, "docs": [_doc("B Person", "Zuni")]}))
    monkeypatch.setattr(build_graph, "EDGES_JSON", str(path))
    edges = build_graph.load_edges()
    assert [e["person"] for e in edges] == ["B Person"]


def test_no_source_is_an_honest_error(tmp_path, monkeypatch):
    monkeypatch.setenv("CORPUS_DB", str(tmp_path / "none.sqlite"))
    monkeypatch.setattr(build_graph, "EDGES_JSON", str(tmp_path / "none.json"))
    try:
        build_graph.load_edges()
    except FileNotFoundError:
        return
    raise AssertionError("expected FileNotFoundError with no corpus source")
