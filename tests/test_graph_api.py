"""The /api/tree and /api/nodes endpoints through dispatch() (plan section 16).

The graph endpoints must answer with an Elasticsearch client that raises:
they read the committed file and never touch the index. Bad parameters
become defaults, never a 500. The rate limit is per bucket.
"""
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(_HERE))
import json  # noqa: E402
from src import dossier  # noqa: E402


class Down:
    def search(self, **kw):
        raise RuntimeError("index unreachable")


def _ip(n):
    return "t%d" % n


def _q(full):
    """dispatch() takes the path and the query string separately, the way the
    HTTP adapters split them."""
    path, _, query = full.partition("?")
    return path, query


def test_tree_and_nodes_answer_with_a_dead_client():
    for path in ("/api/tree", "/api/nodes"):
        status, headers, body = dossier.dispatch(*_q(path), "api-1", client=lambda: Down())
        assert status == 200, path
    status, _, body = dossier.dispatch("/api/tree", "k=french-laundry", "api-2", client=lambda: Down())
    assert status == 200 and b'"resolved": true' in body
    status, _, body = dossier.dispatch("/api/nodes", "q=quin&kind=kitchen", "api-3", client=lambda: Down())
    assert status == 200 and b"Quince" in body


# ── the share-card endpoint (plan section 14, the later route) ────────────

TREE_CARDS = dossier.data_path("tree_cards.json")


def _card_map():
    try:
        with open(TREE_CARDS, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {"cards": {}}


def test_tree_card_serves_share_html_without_the_index():
    """A crawler cannot run the pages' JavaScript, so the user-agent
    rewrite sends /tree and /explorer to the tree-card endpoint: og tags
    from the committed map and the graph, never a call to Elasticsearch.
    The canonical URL is the page fetched, so a dossier share lands on
    the dossier and a tree share on the tree."""
    html = ""
    for path, query, slug in (
            ("/api/tree-card", "k=french-laundry", "french-laundry"),
            ("/tree", "k=french-laundry", "french-laundry"),
            ("/explorer", "q=The%20French%20Laundry", "french-laundry"),
            ("/explorer", "q=Quince", "quince")):
        status, headers, body = dossier.dispatch(path, query, "card-1",
                                                 client=lambda: Down())
        assert status == 200, path
        assert headers["Content-Type"].startswith("text/html"), path
        html = body.decode()
        assert "family tree" in html, path
        assert 'name="twitter:card" content="summary_large_image">' in html, path
        # the card is resolved by the node's slug, so a shared NAME finds
        # its card too
        cards = _card_map().get("cards") or {}
        expected = (cards.get(slug) or {}).get("url") or dossier._BRAND_CARD
        assert 'og:image" content="%s"' % expected in html, (path, query)
        # the canonical URL is the page the crawler fetched
        assert 'og:url" content="https://bonefides.app%s?%s"' \
            % (path, query) in html, path
        # the dossier is the primary destination on the page itself
        assert ">Open the dossier</a>" in html, path


def test_tree_card_falls_back_to_the_figure_free_brand_card():
    """Unknown kitchen, missing k: the brand card, which states no figure,
    so a share can never show a stale count."""
    for q in ("k=zzzqx", "k=", ""):
        status, _, body = dossier.dispatch("/api/tree-card", q, "card-2",
                                           client=lambda: Down())
        assert status == 200, q
        assert dossier._BRAND_CARD.encode() in body, q


def test_tree_resolves_slugs_names_and_folded_articles():
    for q in ("french-laundry", "The French Laundry"):
        status, _, body = dossier.dispatch("/api/tree", "k=" + q.replace(" ", "%20"),
                                           "api-4", client=lambda: Down())
        assert b'"resolved": true' in body, q


def test_unknown_kitchen_returns_200_with_suggestions():
    status, _, body = dossier.dispatch(*_q("/api/tree?k=zzzqx"), "", "api-5",
                                       client=lambda: Down())
    assert status == 200 and b'"resolved": false' in body


def test_bad_parameters_become_defaults_never_500():
    cases = ["/api/tree?k=french-laundry&depth=9",
             "/api/tree?k=french-laundry&depth=zero",
             "/api/tree?k=" + "x" * 500,
             "/api/nodes?q=&kind=bogus",
             "/api/nodes?q=qui&limit=99",
             "/api/nodes?q=qui&near=nothing"]
    for i, path in enumerate(cases):
        status, _, body = dossier.dispatch(*_q(path), "api-6-%d" % i, client=lambda: Down())
        assert status == 200, path


def test_cache_control_is_set_on_the_graph_endpoints():
    status, headers, body = dossier.dispatch("/api/tree", "k=french-laundry", "api-7", client=lambda: Down())
    assert "s-maxage=86400" in headers.get("Cache-Control", "")
    status, headers, body = dossier.dispatch("/api/nodes", "q=qui", "api-8", client=lambda: Down())
    assert "s-maxage=86400" in headers.get("Cache-Control", "")


def test_the_rate_limit_is_per_bucket(monkeypatch):
    # the nodes bucket: 120 in 60 s; the graph scan is stubbed so this only
    # measures the limiter, not 120 walks over the real graph
    monkeypatch.setattr(dossier._graph_mod, "nodes", lambda *a, **k: [])
    for i in range(120):
        status, _, _ = dossier.dispatch(*_q("/api/nodes?q=qui"), "limit-ip", client=lambda: Down())
        assert status == 200, i
    status, _, _ = dossier.dispatch("/api/nodes", "q=qui", "limit-ip", client=lambda: Down())
    assert status == 429
    # a different IP is not affected
    status, _, _ = dossier.dispatch("/api/nodes", "q=qui", "limit-other", client=lambda: Down())
    assert status == 200


def test_tree_booking_comes_from_dossier_booking_by_display_name():
    status, _, body = dossier.dispatch(*_q("/api/tree?k=quince"), "", "api-9",
                                       client=lambda: Down())
    assert status == 200
    import json
    t = json.loads(body)
    want = dossier.dossier_booking(t["root"]["name"])
    assert (t["root"]["booking"] or None) == (want or None)


def _get(path, query, ip):
    return dossier.dispatch(path, query, ip, client=lambda: Down())


def test_connect_returns_the_shortest_chain():
    status, _, body = _get("/api/connect", "a=french-laundry&b=mister-jius", "c-1")
    assert status == 200
    d = json.loads(body)
    assert d["resolved"] and d["found"] and d["length"] == 2
    assert len(d["hops"]) == 2
    for hop in d["hops"]:
        assert hop["via"], "every hop carries its citation"
        assert hop["direction"] in ("forward", "reverse")


def test_connect_states_its_reasons():
    cases = [
        ("a=french-laundry&b=zzzqx", "unknown_b"),
        ("a=zzzqx&b=french-laundry", "unknown_a"),
        ("a=french-laundry&b=french-laundry", "same"),
    ]
    for i, (q, reason) in enumerate(cases):
        status, _, body = _get("/api/connect", q, "c-2-%d" % i)
        d = json.loads(body)
        assert status == 200 and d["resolved"] and not d["found"]
        assert d["reason"] == reason


def test_connect_with_no_params_returns_featured_pairs():
    status, _, body = _get("/api/connect", "", "c-3")
    d = json.loads(body)
    assert status == 200 and d["resolved"] is False
    pairs = d["featured"]["pairs"]
    assert pairs and all(2 <= p["length"] <= 4 for p in pairs)
    assert d["featured"]["tree"]


def test_connect_supports_chef_end_points():
    status, _, body = _get("/api/connect", "a=chef:brandon-jew&b=benu", "c-4")
    d = json.loads(body)
    assert d["resolved"] and d["found"]
    stint = [h for h in d["hops"] if h.get("stint")]
    assert stint, "a chef end point starts with a stint row"
    assert stint[0]["kitchen"]["name"]


def test_ledger_holds_the_rankings():
    status, _, body = _get("/api/ledger", "", "l-1")
    d = json.loads(body)
    assert status == 200
    assert len(d["kitchens"]) > 100
    assert all(r["alumni"] >= 3 for r in d["kitchens"])
    assert d["leaders"]["alumni"]["value"] >= d["kitchens"][0]["alumni"]
    assert d["featured"]["pairs"]
    assert len(d["starred"]) == 26   # every Michelin row, linked or not
    assert {r["status"] for r in d["starred"]} <= {"linked", "move_only", "none"}
    assert d["rules"]["min_alumni"] == 3


def test_ledger_mentor_samples_are_each_mentors_own():
    """A mentor row opens ITS OWN cited moves, not one shared quotation:
    every sample matches a graph move that carries that mentor's credit."""
    from src import graph
    g = graph.load(dossier.data_path("graph.json"))
    # mentor name -> set of (person, source_url) pairs on moves it credits
    credited = {}
    for row in g["moves"]:
        m = row[8]
        if not m:
            continue
        credited.setdefault(m, set()).add(
            (g["by_pid"].get(row[0], [row[0]])[1], row[6]))

    status, _, body = _get("/api/ledger", "", "l-2")
    d = json.loads(body)
    assert status == 200 and len(d["mentors"]) > 1
    for m in d["mentors"]:
        assert m["sample"], m["mentor"]
        for s in m["sample"]:
            pair = (s["person"], s["source_url"])
            assert pair in credited.get(m["mentor"], set()), (
                "sample does not belong to %s" % m["mentor"])
    # the stale-loop-variable bug made every mentor show the same citation
    people = [tuple(sorted(s["person"] for s in m["sample"]))
              for m in d["mentors"]]
    assert len(set(people)) == len(people), "mentor samples are all the same"


def _cold_caches(monkeypatch):
    """The suite shares module-level caches; the numbers tests must see a
    cold method() so the dead-client case is honest (plan section 11)."""
    monkeypatch.setattr(dossier, "_METHOD_CACHE", {"value": None, "at": 0.0})
    monkeypatch.setattr(dossier, "_STATS_CACHE", {"value": None, "at": 0.0})


def test_numbers_serves_local_figures_with_a_dead_client(monkeypatch):
    """ES down: 200, live and fresh null, no-store — but the graph, gate,
    booking and map figures (all local files) still serve (plan section 11)."""
    _cold_caches(monkeypatch)
    status, headers, body = dossier.dispatch("/api/numbers", "", "num-1",
                                             client=lambda: Down())
    assert status == 200
    assert headers.get("Cache-Control") == "no-store"
    d = json.loads(body)
    assert d["live"] is None and d["fresh"] is None
    assert d["graph"]["gate_passed"] > 0
    assert d["gate"]["precision"] > 0
    assert d["booking"]["dossier_names"] > 0
    assert d["map"]["pins"] > 0


def test_numbers_reports_live_and_fresh_with_a_working_client(monkeypatch):
    """The happy path: method() is stubbed so no Elasticsearch is needed,
    but the live/fresh wiring is real."""
    _cold_caches(monkeypatch)
    # stub method() itself — _numbers must use it, not re-query ES
    monkeypatch.setattr(dossier, "method", lambda es: {
        "coverage": {"edges": 9312, "people": 3119, "venues": 4412, "sources": 2221,
                     "date": 1454, "era_bucket": 1165, "venue_hoods": 3786,
                     "action": 4360, "mentor": 332},
        "tiers": {"eater": 4849, "sfgate": 4425, "sfchronicle": 16, "other": 22},
    })
    status, headers, body = dossier.dispatch("/api/numbers", "", "num-2",
                                             client=lambda: Down())
    assert status == 200
    assert "s-maxage=300" in headers.get("Cache-Control", "")
    d = json.loads(body)
    assert d["live"]["edges"] == 9312
    assert d["live"]["coverage"]["mentor"] == 332
    assert d["fresh"] is (d["graph"]["source_moves"] == d["live"]["edges"])
    # gate comes without the internal cue_hash
    assert "cue_hash" not in d["gate"]


def test_numbers_rate_limit_bucket():
    for i in range(30):
        status, _, _ = dossier.dispatch("/api/numbers", "", "num-lim", client=lambda: Down())
        assert status == 200, i
    status, _, _ = dossier.dispatch("/api/numbers", "", "num-lim", client=lambda: Down())
    assert status == 429


def test_numbers_serves_local_figures_without_elasticsearch_env(monkeypatch):
    """A misconfigured deployment (missing ELASTIC_ENDPOINT/KEY) must not 500
    /api/numbers: the endpoint runs before the eager client, so its local
    figures still serve (Greptile PR-36 review)."""
    monkeypatch.delenv("ELASTIC_ENDPOINT", raising=False)
    monkeypatch.delenv("ELASTIC_API_KEY", raising=False)
    _cold_caches(monkeypatch)
    status, headers, body = dossier.dispatch("/api/numbers", "", "num-env",
                                             client=None)  # the real default
    assert status == 200
    assert headers.get("Cache-Control") == "no-store"
    d = json.loads(body)
    assert d["live"] is None and d["fresh"] is None
    assert d["graph"]["gate_passed"] > 0
