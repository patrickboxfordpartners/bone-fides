"""The in-memory lineage index (src/local_index.py) and its corpus file.

The hosted Elasticsearch cluster expired; the read path now answers the same
requests from ui/edges.json. These tests lock each request shape dossier.py
and es_query.py send, the response shapes they parse, and the corpus file's
contract (every row still passes the citation gate). Hermetic: no network.
"""
import json
import os
import re

import pytest

from scripts.export_edges import build_docs
from src import dossier
from src.es_query import find_edges
from src.local_index import LocalIndex, UnsupportedQuery, edges_path, tokens

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _doc(person, fv, tv, role="chef", evidence="", **kw):
    venue_bits = [v for v in (fv, tv) if v]
    d = {"person": person, "person_text": person, "from_venue": fv,
         "to_venue": tv, "venue_text": " ".join(venue_bits), "role": role,
         "role_bucket": kw.pop("role_bucket", "chef"), "era_bucket": None,
         "year": None, "venue_hoods": [], "action": "JOINED", "mentor": None,
         "date": None, "evidence": evidence, "confidence": "high",
         "source_url": kw.pop("source_url", "https://sf.eater.com/a"),
         "source": "eater", "source_image": None, "published_at": None}
    d.update(kw)
    return d


@pytest.fixture
def idx():
    return LocalIndex([
        _doc("Alice Waters", None, "Chez Panisse",
             evidence="Alice Waters opened Chez Panisse in 1971."),
        _doc("Brandon Jew", "Quince", "Mister Jiu's", role_bucket="chef",
             evidence="Jew left Quince to open Mister Jiu's.",
             venue_hoods=["Chinatown"]),
        _doc("Belinda Leong", "Manresa", "b. patisserie", role="pastry chef",
             role_bucket="pastry", venue_hoods=["Pacific Heights"],
             evidence="Leong ran pastry at Manresa before b. patisserie."),
        _doc("Chris Kronner", "Slow Club", "Bar Tartine", source=None,
             source_url="https://www.sfgate.com/x",
             evidence="Kronner cooked at Slow Club, then Bar Tartine."),
    ])


# ---- retrieval: find_edges' RRF request and its keyword-only retry ----

def test_find_edges_rrf_ranks_exact_names_first(idx):
    hits = find_edges(idx, "Chez Panisse", size=5)
    assert hits and hits[0]["_source"]["to_venue"] == "Chez Panisse"
    assert hits[0]["_score"] > 0


def test_find_edges_fuzzy_auto_tolerates_typos(idx):
    # one edit on a 5-char term, two on a longer one: Elasticsearch AUTO
    assert find_edges(idx, "Panise", size=5)[0]["_source"]["to_venue"] == "Chez Panisse"
    assert find_edges(idx, "Kronnerr", size=5)[0]["_source"]["person"] == "Chris Kronner"


def test_short_terms_need_an_exact_match(idx):
    # AUTO allows zero edits up to 2 chars: "jw" must not fuzz to "jew"
    assert find_edges(idx, "jw", size=5) == []


def test_post_filter_facets_gate_the_window(idx):
    hits = find_edges(idx, "Manresa Quince", size=10, role="pastry")
    assert [h["_source"]["person"] for h in hits] == ["Belinda Leong"]
    hits = find_edges(idx, "Manresa Quince", size=10, role="pastry", hood="Chinatown")
    assert hits == []


def test_keyword_only_retry_shape(idx):
    body = {"size": 3, "retriever": {"standard": {"query": {"bool": {"should": [
        {"match": {"person_text": {"query": "Waters", "fuzziness": "AUTO"}}}]}}}}}
    hits = idx.search(index="x", body=body)["hits"]["hits"]
    assert [h["_source"]["person"] for h in hits] == ["Alice Waters"]


# ---- filters, aggregations, count ----

def test_terms_filter_and_source_projection(idx):
    r = idx.search(body={"size": 10, "query": {"bool": {"filter": [
        {"terms": {"person.keyword": ["Brandon Jew", "Nobody"]}}]}},
        "_source": ["person", "to_venue"]})
    assert r["hits"]["hits"][0]["_source"] == {"person": "Brandon Jew", "to_venue": "Mister Jiu's"}


def test_wildcard_suggest_with_terms_agg(idx):
    body = {"size": 0,
            "query": {"wildcard": {"to_venue.keyword": {"value": "*jiu*", "case_insensitive": True}}},
            "aggs": {"names": {"terms": {"field": "to_venue.keyword", "size": 20}}}}
    r = idx.search(body=body)
    assert r["hits"]["hits"] == []
    assert [b["key"] for b in r["aggregations"]["names"]["buckets"]] == ["Mister Jiu's"]


def test_suggest_goes_through_dossier(idx):
    assert dossier.suggest(idx, "tart") == ["Bar Tartine"]


def test_exists_filter_cardinality_and_must_not(idx):
    r = idx.search(body={"size": 0, "aggs": {
        "hoods": {"filter": {"exists": {"field": "venue_hoods"}}},
        "people": {"cardinality": {"field": "person.keyword"}}}})
    assert r["aggregations"]["hoods"]["doc_count"] == 2
    assert r["aggregations"]["people"]["value"] == 4
    r = idx.search(body={"size": 10, "query": {"bool": {"must_not": {
        "exists": {"field": "source"}}}}, "_source": ["source", "source_url"]})
    assert [h["_source"]["source_url"] for h in r["hits"]["hits"]] == ["https://www.sfgate.com/x"]


def test_composite_pages_through_every_value(idx):
    seen, after = [], None
    while True:
        comp = {"size": 2, "sources": [{"v": {"terms": {"field": "to_venue.keyword"}}}]}
        if after:
            comp["after"] = after
        agg = idx.search(body={"size": 0, "aggs": {"v": {"composite": comp}}})["aggregations"]["v"]
        seen += [b["key"]["v"] for b in agg["buckets"]]
        after = agg.get("after_key")
        if not agg["buckets"] or not after:
            break
    assert sorted(seen) == sorted(["Chez Panisse", "Mister Jiu's", "b. patisserie", "Bar Tartine"])
    assert len(seen) == len(set(seen))


def test_count(idx):
    assert idx.count(index="bone-fides-edges") == {"count": 4}


def test_unsupported_shapes_fail_loudly(idx):
    with pytest.raises(UnsupportedQuery):
        idx.search(body={"query": {"geo_distance": {}}})
    with pytest.raises(UnsupportedQuery):
        idx.search(body={"size": 0, "aggs": {"x": {"histogram": {}}}})
    with pytest.raises(UnsupportedQuery):
        idx.index(index="bone-fides-tips", document={})


def test_tokens_fold_accents_and_apostrophes():
    assert tokens("Jardinière") == ["jardiniere"]
    assert tokens("Mister Jiu’s") == tokens("Mister Jiu's") == ["mister", "jius"]


# ---- the export: graph rows back to edge docs ----

def test_export_picks_the_spelling_the_quote_uses():
    graph = {
        "people": [["jane-doe", "Jane Doe", False]],
        "kitchens": [["slanteddoor", "The Slanted Door", "slanted-door", 0, ["Slanted Door"]],
                     ["nopa", "Nopa", "nopa", 0, []]],
        "moves": [["jane-doe", 0, 1, "sous chef", 2014, "eater", "https://sf.eater.com/j",
                   "Jane Doe left Slanted Door to cook at Nopa.", None, "high",
                   "JOINED", 2, "move"]],
    }
    (d,) = build_docs(graph, {"https://sf.eater.com/j": "https://img/j.jpg"}, maps=None)
    assert d["person"] == "Jane Doe"
    assert d["to_venue"] == "Nopa"
    assert d["from_venue"] in ("Slanted Door", "The Slanted Door")
    assert d["year"] == 2014 and d["date"] == "2014" and d["era_bucket"]
    assert d["source_image"] == "https://img/j.jpg"
    assert d["source"] == "eater" and d["published_at"] is None


# ---- the committed corpus and the live read path ----

def test_committed_corpus_rows_all_pass_the_citation_gate():
    with open(edges_path()) as f:
        docs = json.load(f)["docs"]
    assert len(docs) > 4000
    failing = [d for d in docs if not dossier.citation_reason(d)]
    assert failing == []
    assert all(d["source_url"] and d["evidence"] for d in docs)


def test_dispatch_serves_search_from_the_local_corpus():
    status, _, body = dossier.dispatch("/api/search", "q=Chez+Panisse", "10.9.9.1")
    d = json.loads(body)
    assert status == 200
    assert not d.get("index_unreachable")
    assert d["resolved"] and d["lineage"]
    for row in d["lineage"]:
        assert row["source_url"]


def test_vercel_build_ships_the_index_and_its_corpus():
    with open(os.path.join(ROOT, "vercel-app", "build.sh")) as f:
        sh = f.read()
    assert re.search(r"\.\./src/local_index\.py", sh)
    assert re.search(r"\.\./ui/edges\.json", sh)
