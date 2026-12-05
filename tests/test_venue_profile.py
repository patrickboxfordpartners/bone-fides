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


def test_venue_profile_folds_formatting_but_not_branches():
    # the formatting-only _booking_key fold: case, accents, punctuation
    assert dossier._venue_profile("hilda and jesse")["name"] == "Hilda And Jesse"
    assert dossier._venue_profile("HILDA AND JESSE!")["name"] == "Hilda And Jesse"
    assert dossier._venue_profile("zzzqx-not-a-kitchen") is None


def test_the_leading_article_folds_for_the_pins_own_name():
    """A pin's lineage_name drops the article the city file keeps: the
    Fly Trap pin searches 'Fly Trap', the bundled venue is 'The Fly
    Trap' — one room, one card (Greptile P1)."""
    prof = dossier._venue_profile("Fly Trap")
    assert prof is not None
    assert prof["name"] == "The Fly Trap"
    assert prof["booking"]["opentable"] == "https://www.opentable.com/the-fly-trap"
    # article folding never merges a branch: the suffix stays
    assert dossier._physical_key("The A16 Oakland") != dossier._physical_key("A16")


def test_a_branch_gets_no_borrowed_card():
    """venue_key merges branches ("A16 Oakland" -> A16) for lineage; a card
    that carries a booking link must not, or the reader is handed the San
    Francisco room's reservation page for the Oakland query (Greptile P1).
    The formatting-only fold finds the SF room only when the query names
    the SF room."""
    assert dossier._venue_profile("A16") is not None
    assert dossier._venue_profile("A16")["name"] == "A16"
    # the branch is a different physical venue: no match, no card — the
    # honest empty state, never the wrong room's booking page
    assert dossier._venue_profile("A16 Oakland") is None


def test_the_outage_boundary_is_the_only_dossier_path():
    """The index-reading sequence must run exactly once, inside the outage
    boundary (a previous fix added the boundary without deleting the
    original block, leaving an unguarded second pass that could 500
    during an outage). Lock the shape so it cannot come back."""
    src = open(dossier.__file__, encoding="utf-8").read()
    body = src.split("def _search(")[1].split("\ndef ")[0]
    assert body.count("assemble_dossier(q,") == 1, \
        "_search must call assemble_dossier exactly once"
    assert body.count("fetch_person_edges(es") == 1, \
        "_search must read completion edges exactly once"
    # the guarded block, not an unguarded copy
    assert "try:" in body and body.index("try:") < body.index(
        "assemble_dossier(q,"), "the only dossier path must sit inside the try"


def test_missing_credentials_still_serve_the_venue_card():
    """client() raises before _search even starts when the index
    credentials are absent; the search must still answer 200 with the
    venue's bundled card (Greptile P1: dispatch created the client
    outside the fallback boundary)."""
    def no_client():
        raise KeyError("ELASTIC_ENDPOINT")

    status, _, body = dossier.dispatch(
        "/api/search", "q=Hilda%20And%20Jesse", "vp-3", client=no_client)
    assert status == 200
    d = __import__("json").loads(body)
    assert d["index_unreachable"] is True
    assert d["venue"]["name"] == "Hilda And Jesse"


def test_an_outage_mid_search_still_serves_the_venue_card():
    """The outage boundary must cover the whole index-reading sequence, not
    only the first search. Here the hybrid search answers, the facet probe
    inside assemble_dossier fails — the venue card still serves
    (Greptile P1)."""

    class FailsOnTheProbe:
        """Answers the hybrid search, dies on every later read."""

        def __init__(self):
            self.calls = 0

        def search(self, index=None, body=None):
            self.calls += 1
            if self.calls == 1:
                return {"hits": {"hits": []}}
            raise RuntimeError("index failed mid-search")

    flaky = FailsOnTheProbe()
    status, _, body = dossier.dispatch(
        "/api/search", "q=Hilda%20And%20Jesse&role=chef", "vp-4",
        client=lambda: flaky)
    assert status == 200
    d = __import__("json").loads(body)
    assert d["index_unreachable"] is True
    assert d["venue"]["name"] == "Hilda And Jesse"
    assert flaky.calls >= 2  # the failure was a later read, not the first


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
