"""The share-card renderer's pure pieces (plan section 14, the later route).

Rendering needs headless Chrome and the Blob store; the plan that decides
which kitchens get a card, the page that states a kitchen's figures, and
the fingerprint of what the drawing shows are pure and must be testable
without them — they are the honesty mechanism that keeps a card from
stating a figure the site does not, and a label the graph no longer has.
"""
import importlib.util
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
sys.path.insert(0, _ROOT)

_spec = importlib.util.spec_from_file_location(
    "render_tree_cards_test",
    os.path.join(_ROOT, "scripts", "render_tree_cards.py"))
render_tree_cards = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(render_tree_cards)


def _tree(reach, starred, name="Test Kitchen", children=None):
    return {"root": {"name": name},
            "summary": {"reach": reach, "starred": starred},
            "children": children or []}


def test_card_page_states_the_payloads_figures_and_escapes_the_name():
    html = render_tree_cards.card_page(_tree(185, 11, name='A&M <"test">'))
    assert "A&amp;M &lt;&quot;test&quot;&gt;" in html
    assert "185" in html and "11" in html
    assert "of them Michelin-starred" in html


def test_the_kitchen_name_is_visible_on_the_card_itself():
    """The <title> never reaches a screenshot — only body content does.
    A share must say whose tree it is on its face (Greptile P1)."""
    name = "Culinary Institute of America at Greystone"
    html = render_tree_cards.card_page(_tree(4, 1, name=name))
    assert "<h1>Culinary Institute of America at Greystone</h1>" in html


def test_an_unstarred_tree_omits_the_sentence_rather_than_asserting_zero():
    html = render_tree_cards.card_page(_tree(7, 0))
    assert "7" in html
    assert "Michelin-starred" not in html


def test_the_card_prints_where_its_lineage_lives():
    """A share card floats free of its link — screenshots get saved and
    reposted — so it must carry the site on its face."""
    html = render_tree_cards.card_page(_tree(4, 1))
    assert "bonefides.app" in html


def test_the_fingerprint_covers_what_the_drawing_shows():
    """The drawing prints descendant names and their stars: a renamed
    descendant or a changed star rating must change the fingerprint even
    when the root's figures hold. Bookings never appear on the card, so
    they must not churn it (Greptile P2)."""
    kid = {"name": "Kid", "stars": 1, "children": []}
    base = {"root": {"name": "Root", "stars": 0},
            "summary": {"reach": 10, "starred": 1}, "children": [dict(kid)]}
    renamed = {"root": {"name": "Root", "stars": 0},
               "summary": {"reach": 10, "starred": 1},
               "children": [{"name": "Renamed", "stars": 1, "children": []}]}
    restarred = {"root": {"name": "Root", "stars": 0},
                 "summary": {"reach": 10, "starred": 1},
                 "children": [{"name": "Kid", "stars": 2, "children": []}]}
    booked = {"root": {"name": "Root", "stars": 0,
                       "booking": {"resy": "https://r"}},
              "summary": {"reach": 10, "starred": 1},
              "children": [{"name": "Kid", "stars": 1, "children": [],
                            "booking": {"resy": "https://r"}}]}
    fp = render_tree_cards.tree_fingerprint(base)
    assert fp == render_tree_cards.tree_fingerprint(booked)
    assert fp != render_tree_cards.tree_fingerprint(renamed)
    assert fp != render_tree_cards.tree_fingerprint(restarred)
    # the site host is printed on the card, so a domain change re-renders it
    old_site = render_tree_cards.SITE
    try:
        render_tree_cards.SITE = "https://example.test"
        assert fp != render_tree_cards.tree_fingerprint(base)
    finally:
        render_tree_cards.SITE = old_site


def test_the_plan_keeps_a_card_only_while_its_figures_and_tree_hold():
    entries = [
        ("same", {"name": "Same", "reach": 10, "starred": 2}, "fp-a"),
        ("moved", {"name": "Moved", "reach": 7, "starred": 0}, "fp-b"),
        ("relabeled", {"name": "Relabeled", "reach": 3, "starred": 1}, "fp-c2"),
        ("nocard", {"name": "No Card", "reach": 3, "starred": 0}, "fp-d"),
    ]
    old = {
        "same": {"name": "Same", "reach": 10, "starred": 2,
                 "tree": "fp-a", "url": "https://x/s.png"},
        "moved": {"name": "Moved", "reach": 6, "starred": 0,
                  "tree": "fp-b", "url": "https://x/m.png"},
        "relabeled": {"name": "Relabeled", "reach": 3, "starred": 1,
                      "tree": "fp-c1", "url": "https://x/r.png"},
        "nocard": {"name": "No Card", "reach": 3, "starred": 0,
                   "tree": "fp-d", "url": None},
    }
    todo, keep = render_tree_cards.card_plan(entries, old)
    # figures and drawn tree unchanged with a url: the card still states
    # the truth
    assert keep == {"same": old["same"]}
    # the reach changed; the drawn tree changed; and no url yet — all
    # three must render
    assert todo == [("moved", {"name": "Moved", "reach": 7, "starred": 0}, "fp-b"),
                    ("relabeled", {"name": "Relabeled", "reach": 3, "starred": 1}, "fp-c2"),
                    ("nocard", {"name": "No Card", "reach": 3, "starred": 0}, "fp-d")]
    # --all re-renders everything
    todo_all, keep_all = render_tree_cards.card_plan(entries, old, force_all=True)
    assert len(todo_all) == 4 and keep_all == {}
