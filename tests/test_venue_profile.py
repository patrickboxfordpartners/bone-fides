"""A venue with no cited lineage still gets its card (owner directive).

Clicking a restaurant must never leave the rail empty: no lineage means
no cited moves to show, not no restaurant. The venue's own knowledge —
name, Michelin star, website, verified booking pages — comes from the
bundled city/booking files, so it serves without the index, and it also
serves when the index cannot be reached at all (observed in the wild:
ES Cloud's embedding endpoint 403s and every hybrid search 500s).
"""
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(_HERE))

from src import dossier  # noqa: E402


class Down:
    def search(self, **kw):
        raise RuntimeError("index unreachable")


def test_venue_profile_serves_from_the_bundled_city_files():
    prof = dossier._venue_profile("Hilda And Jesse")
    assert prof is not None
    assert prof["name"] == "Hilda And Jesse"
    assert prof["michelin"] is True
    # the same verified page the map pin shows, by the same exact name
    assert prof["booking"]["opentable"].startswith("https://www.opentable.com/")
    assert "lineage" not in prof  # a profile states what it knows, no more


def test_venue_profile_folds_the_query_like_every_identity_rule():
    # case and the leading article fold through the shared venue_key —
    # the same discipline every identity match on the site uses
    assert dossier._venue_profile("hilda and jesse")["name"] == "Hilda And Jesse"
    assert dossier._venue_profile("The Hilda And Jesse")["name"] == "Hilda And Jesse"
    assert dossier._venue_profile("zzzqx-not-a-kitchen") is None


def test_unreachable_index_serves_the_venue_card_not_a_500():
    """ES Cloud's embedding endpoint 403s and the whole hybrid request
    fails (the live Quince outage). The search must answer 200 with the
    venue's card and say the index is unreachable, the way /api/numbers
    serves live:null — not a 500 that leaves the rail empty."""
    status, _, body = dossier.dispatch(
        "/api/search", "q=Hilda%20And%20Jesse", "vp-1", client=lambda: Down())
    assert status == 200
    d = __import__("json").loads(body)
    assert d["resolved"] is False
    assert d["index_unreachable"] is True
    assert d["venue"]["name"] == "Hilda And Jesse"
    assert d["venue"]["michelin"] is True
    assert d["venue"]["booking"]["opentable"].startswith("https://")


def test_unreachable_index_without_a_known_venue_says_so():
    status, _, body = dossier.dispatch(
        "/api/search", "q=zzzqx", "vp-2", client=lambda: Down())
    assert status == 200
    d = __import__("json").loads(body)
    assert d["index_unreachable"] is True
    assert "venue" not in d


def test_find_edges_falls_back_to_the_keyword_leg_when_hybrid_fails():
    """The hybrid request needs the index to embed the query for the
    sparse_vector leg; when that fails, the keyword leg alone must still
    answer — same facet gates, same citations, only ranking signal lost."""
    from src.es_query import find_edges

    class HalfDown:
        def __init__(self):
            self.calls = []

        def search(self, index=None, body=None):
            self.calls.append(body)
            if "rrf" in (body or {}).get("retriever", {}):
                raise RuntimeError("inference endpoint unauthorized")
            return {"hits": {"hits": [{"_source": {"person": "P",
                                                  "from_venue": "A",
                                                  "to_venue": "B"}}]}}

    es = HalfDown()
    hits = find_edges(es, "quince", role="chef")
    assert len(hits) == 1
    assert len(es.calls) == 2
    assert "rrf" in es.calls[0]["retriever"]
    # the retry keeps the facet gate and drops the semantic leg
    assert "standard" in es.calls[1]["retriever"]
    assert es.calls[1]["post_filter"] == {"term": {"role_bucket": "chef"}}


def test_find_edges_raises_when_the_keyword_leg_also_fails():
    from src.es_query import find_edges

    class AllDown:
        def search(self, index=None, body=None):
            raise RuntimeError("index unreachable")

    try:
        find_edges(AllDown(), "quince")
    except RuntimeError:
        pass
    else:
        raise AssertionError("a fully-down index must raise so the caller's"
                             " index_unreachable path can take over")
