"""The local corpus write store (src/corpus_store.py).

The ES cluster expired; expensive Mistral output now lands in a local
SQLite file that cannot. These tests lock the storage contract: idempotent
edges, a resume ledger, gate-failing rows kept (only the display gate
decides what is served), and the export preferring the store.
Hermetic: temp SQLite files only.
"""
import json
import os
import sqlite3

import pytest

from src import corpus_store, dossier
from scripts import export_edges


def _doc(person="Jane Doe", fv="Nopa", tv="Chez Panisse", role="chef",
         action="JOINED", url="https://sf.eater.com/a",
         evidence="Jane Doe left Nopa for Chez Panisse in 2014."):
    return {"person": person, "from_venue": fv, "to_venue": tv, "role": role,
            "action": action, "source_url": url, "evidence": evidence,
            "year": 2014, "confidence": "high", "source": "eater"}


@pytest.fixture
def store(tmp_path, monkeypatch):
    path = str(tmp_path / "corpus.sqlite")
    monkeypatch.setenv("CORPUS_DB", path)
    monkeypatch.setattr(export_edges, "OUT", str(tmp_path / "edges.json"), raising=False)
    return corpus_store


def test_ingest_is_idempotent(store):
    d = _doc()
    assert store.ingest_docs([d]) == (1, 0)
    assert store.ingest_docs([d]) == (0, 1)
    assert len(store.all_docs()) == 1


def test_same_move_different_quote_is_a_duplicate(store):
    a = _doc(evidence="He left Nopa for Chez Panisse.")
    b = _doc(evidence="After Nopa, Chez Panisse hired him.")
    store.ingest_docs([a, b])
    assert len(store.all_docs()) == 1


def test_different_moves_both_land(store):
    store.ingest_docs([_doc(), _doc(tv="Zuni Cafe")])
    assert len(store.all_docs()) == 2


def test_gate_failing_moves_are_stored_but_not_counted_as_passing(store):
    passing = _doc()
    failing = _doc(evidence="He was a guest at Chez Panisse once.",
                   person="Guest Person", url="https://sf.eater.com/b")
    store.ingest_docs([passing, failing])
    stored, passing_count = store.counts()
    assert stored == 2
    assert passing_count == 1
    assert dossier.citation_reason(failing) is None


def test_resume_ledger_records_done_urls(store):
    store.ingest_docs([_doc(url="https://sf.eater.com/a"),
                       _doc(url="https://sf.eater.com/b", tv="Zuni Cafe")])
    assert store.done_urls() == {"https://sf.eater.com/a", "https://sf.eater.com/b"}


def test_export_prefers_the_store_when_present(store, tmp_path):
    store.ingest_docs([_doc(), _doc(evidence="guest once", person="Guest Person",
                                    url="https://sf.eater.com/b")])
    export_edges.main()
    data = json.load(open(tmp_path / "edges.json"))
    assert data["built_from"] == "crawl/corpus.sqlite"
    assert len(data["docs"]) == 2  # the store is exported whole; the gate is per-display


def test_export_collapses_duplicate_identities_keeping_the_richest(store, tmp_path):
    lean = _doc(evidence="He moved.")
    rich = dict(_doc(evidence="He moved."), date="2014", year=2014,
                mentor="Thomas Keller", source_image="https://img/x.jpg")
    store.ingest_docs([lean])          # store blocks the duplicate on insert
    store.ingest_docs([rich])          # same identity -> skipped
    # feed the duplicate pair through the export directly (historical shape)
    from scripts.export_edges import dedupe_docs
    out = dedupe_docs([lean, rich])
    assert len(out) == 1
    assert out[0]["mentor"] == "Thomas Keller"


def test_merge_docs_ties_go_to_the_later_store_row_and_carry_source_image(store):
    """The export and the graph builder share one merge policy: the
    extraction-richest row wins, ties go to the later row (callers pass
    served rows first and store rows last, since the store is fresher), and
    discovery-layer source_image is carried over so the fresher extraction
    never drops a photo."""
    served = dict(_doc(), evidence="Old quote.", source="eater",
                  source_image="https://img/x.jpg")
    stored = dict(_doc(), evidence="Fresher quote.", source="sfgate")
    out = corpus_store.merge_docs([served, stored])
    assert len(out) == 1
    assert out[0]["evidence"] == "Fresher quote."
    assert out[0]["source"] == "sfgate"
    assert out[0]["source_image"] == "https://img/x.jpg"

    # a row with more extraction detail beats a later lean one
    rich = dict(_doc(), mentor="Thomas Keller")
    lean = _doc()
    out = corpus_store.merge_docs([rich, lean])
    assert out[0]["mentor"] == "Thomas Keller"


def test_export_unions_with_the_served_corpus_by_default(store, tmp_path, monkeypatch):
    out = tmp_path / "edges.json"
    out.write_text(json.dumps({"v": 1, "docs": [_doc(), _doc(tv="Zuni"),
                                                _doc(tv="Nopa")]}))
    monkeypatch.setattr(export_edges, "OUT", str(out))
    store.ingest_docs([_doc()])
    # a partial source can only grow the served corpus — union, not replace
    export_edges.main()
    assert len(json.load(open(out))["docs"]) == 3
    # --force is the deliberate-shrink override
    export_edges.main(force=True)
    assert len(json.load(open(out))["docs"]) == 1


def test_store_file_round_trips_across_connections(store):
    store.ingest_docs([_doc()])
    conn = sqlite3.connect(os.environ["CORPUS_DB"])
    rows = conn.execute("SELECT COUNT(*) FROM edges").fetchone()[0]
    conn.close()
    assert rows == 1
    assert store.exists()


def test_corpus_sqlite_is_gitignored():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(root, ".gitignore")) as f:
        assert "crawl/corpus.sqlite" in f.read()
