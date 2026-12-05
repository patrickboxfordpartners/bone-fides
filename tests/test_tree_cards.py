"""The share-card renderer's pure pieces (plan section 14, the later route).

Rendering needs headless Chrome and the Blob store; the plan that decides
which kitchens get a card, and the page that states a kitchen's figures,
are pure and must be testable without them — the preservation rule is the
honesty mechanism that keeps a card from stating a figure the site does not.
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


def _tree(reach, starred, name="Test Kitchen"):
    return {"root": {"name": name},
            "summary": {"reach": reach, "starred": starred},
            "children": []}


def test_card_page_states_the_payloads_figures_and_escapes_the_name():
    html = render_tree_cards.card_page(_tree(185, 11, name='A&M <"test">'))
    assert "A&amp;M &lt;&quot;test&quot;&gt;" in html
    assert "185" in html and "11" in html
    assert "of them Michelin-starred" in html


def test_the_card_prints_where_its_lineage_lives():
    """A share card floats free of its link — screenshots get saved and
    reposted — so it must carry the site on its face."""
    html = render_tree_cards.card_page(_tree(4, 1))
    assert "bone-fides-pat-mitchells-projects.vercel.app" in html


def test_an_unstarred_tree_omits_the_sentence_rather_than_asserting_zero():
    html = render_tree_cards.card_page(_tree(7, 0))
    assert "7" in html
    assert "Michelin-starred" not in html


def test_the_plan_keeps_a_card_only_while_its_figures_hold():
    rows = [
        {"kitchen": {"slug": "same", "name": "Same"}, "reach": 10, "starred": 2},
        {"kitchen": {"slug": "moved", "name": "Moved"}, "reach": 7, "starred": 0},
        {"kitchen": {"slug": "nocard", "name": "No Card"}, "reach": 3, "starred": 0},
    ]
    old = {
        "same": {"name": "Same", "reach": 10, "starred": 2, "url": "https://x/s.png"},
        "moved": {"name": "Moved", "reach": 6, "starred": 0, "url": "https://x/m.png"},
        "nocard": {"name": "No Card", "reach": 3, "starred": 0, "url": None},
    }
    todo, keep = render_tree_cards.card_plan(rows, old)
    # unchanged figures with a url: the card still states the truth
    assert keep == {"same": old["same"]}
    # the reach changed, so the old card would state a figure the site
    # does not; no url yet, so there is no card to keep
    assert todo == [("moved", {"name": "Moved", "reach": 7, "starred": 0}),
                    ("nocard", {"name": "No Card", "reach": 3, "starred": 0})]
    # --all re-renders everything
    todo_all, keep_all = render_tree_cards.card_plan(rows, old, force_all=True)
    assert len(todo_all) == 3 and keep_all == {}
