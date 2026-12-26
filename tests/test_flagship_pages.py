"""Text rules for the flagship pages (plan section 16, test_flagship_pages).

Honesty is the brand: no typed figures, no stale claims, no investor-speak.
The rules run on the committed HTML: the visible text of a page may hold no
multi-digit number except a four-digit year, because every figure is a
data-fig slot that shows an em dash until its API payload arrives. The
chrome and design tokens are checked so the pages stay one theme.
"""
import os
import re
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

UI = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "ui")
# The seven pages the flagship work creates, rebuilds or touches
# (plan section 6). The landing was rebuilt in release step 5, so the
# typed-figure and hex rules now cover it like the other flagship pages.
# The method page states the score FORMULA (55/25/20, weights 12/8/6/3) — those
# are the definition of the score, not corpus claims, so the figure rule
# never applied to it. The explorer keeps its own identity (plan section
# 15, "Not changed") and is outside these style rules.
PAGES = ["ledger.html", "numbers.html", "tree.html", "connect.html",
         "landing.html", "explorer.html", "method.html"]
FIGURE_RULE_PAGES = ["ledger.html", "numbers.html", "landing.html"]
HEX_RULE_PAGES = ["ledger.html", "numbers.html", "tree.html", "connect.html",
                  "method.html", "landing.html"]


def _page(name):
    path = os.path.join(UI, name)
    if not os.path.exists(path):
        pytest.skip("%s not built yet" % name)
    return open(path, encoding="utf-8").read()


def _visible_text(html):
    """The text a reader sees: style and script bodies removed, tags
    stripped. Attributes (aria-label, href, data-fig) are not text. HTML
    entities decode to their characters, so they are resolved first —
    `&#8646;` is an arrow, not a figure."""
    html = re.sub(r"&#[0-9a-fA-F]+;", " ", html)
    html = re.sub(r"&[a-z]+;", " ", html)
    html = re.sub(r"<style.*?</style>", " ", html, flags=re.S | re.I)
    html = re.sub(r"<script.*?</script>", " ", html, flags=re.S | re.I)
    return re.sub(r"<[^>]+>", " ", html)


@pytest.mark.parametrize("page", FIGURE_RULE_PAGES)
def test_no_typed_figures_in_visible_text(page):
    """A multi-digit number in the shipped text is a typed figure; only a
    four-digit year may appear (plan section 16: "no number of two or more
    digits except a four-digit year"). Single-digit section ordinals and
    figure numbers are layout, not claims."""
    text = _visible_text(_page(page))
    for m in re.finditer(r"\d[\d,]*\d|\d\d", text):
        token = m.group(0)
        # a four-digit year standing alone is permitted
        if re.fullmatch(r"(19|20)\d{2}", token):
            continue
        ctx = text[max(0, m.start() - 6):m.end() + 6]
        if re.search(r"\b(19|20)\d{2}\b", ctx):
            continue
        pytest.fail("typed figure %r in %s — figures are data-fig slots" % (token, page))


@pytest.mark.parametrize("page", PAGES)
def test_stale_claims_are_absent(page):
    text = _visible_text(_page(page))
    for stale in ("262", "37 documented", "21 chefs", "All 26"):
        assert stale not in text, (stale, page)


def test_numbers_page_forbids_investor_speak():
    text = _visible_text(_page("numbers.html")).lower()
    for word in ("customers", "revenue", "users", "traction",
                 "trusted by", "clients"):
        # whole words only: "traction" must not fire on "extraction"
        assert not re.search(r"\b%s\b" % word, text), word


@pytest.mark.parametrize("page", ["tree.html", "connect.html", "ledger.html"])
def test_graph_pages_never_claim_influence(page):
    text = _visible_text(_page(page)).lower()
    for word in ("influence", "descendants", "trained by", "protege", "protégé"):
        assert word not in text, (word, page)


def test_numbers_contact_link():
    html = _page("numbers.html")
    assert "mailto:patrick@boxfordpartners.com" in html
    # the mockup's sample-export offer does not exist; do not offer it
    assert "sample export" not in _visible_text(html).lower()


def test_landing_ways_cards_stagger_without_motion_by_default():
    html = _page("landing.html")
    assert "@keyframes way-in" in html
    assert "ways-anim" in html and "IntersectionObserver" in html
    assert "if (!grid || REDUCE || !('IntersectionObserver' in window)) return;" in html


def test_landing_proof_checks_tick_in_and_hero_has_no_rest_line():
    html = _page("landing.html")
    assert "@keyframes gate-in" in html and "gate-anim" in html
    assert "if (!anat || REDUCE || !('IntersectionObserver' in window)) return;" in html
    # the hero tree's trailing "Also one move out" line was removed for calm
    assert "Also one move out" not in html


def test_landing_hero_tree_motion_has_a_reduced_path():
    """The hero tree draws in on load and a hovered branch lights its path;
    reduced motion skips the draw-in and shows the final state."""
    html = _page("landing.html")
    assert "@keyframes vt-in" in html and "@keyframes vt-draw" in html
    assert "vt-lit" in html and "vt-lit-root" in html
    assert "prefers-reduced-motion" in html
    assert "if (!REDUCE) panel.classList.add('vt-anim')" in html


def test_landing_edges_label():
    html = _page("landing.html")
    assert re.search(r'id="n-edges"', html)
    assert re.search(r"Moves on record", html)


@pytest.mark.parametrize("page", PAGES)
def test_reduced_motion_rule_exists(page):
    html = _page(page)
    assert "prefers-reduced-motion" in html, page


@pytest.mark.parametrize("page", HEX_RULE_PAGES)
def test_no_font_size_under_10_5_px(page):
    html = _page(page)
    for m in re.finditer(r"font-size\s*:\s*([\d.]+)px", html):
        assert float(m.group(1)) >= 10.5, (page, m.group(0))


@pytest.mark.parametrize("page", HEX_RULE_PAGES)
def test_no_hex_colour_outside_root(page):
    """The theme lives in :root; every colour elsewhere is a token use, so
    a stray hex is a new visual identity (owner decision: no new identity).
    HTML entities (`&#8646;` is an arrow) are not colours."""
    html = _page(page)
    html = re.sub(r"&#[0-9a-fA-F]+;", " ", html)
    root = re.search(r":root\s*\{(.*?)\}", html, re.S)
    outside = html
    if root:
        outside = html.replace(root.group(0), "")
    assert not re.search(r"#[0-9a-fA-F]{3,8}\b", outside), page


@pytest.mark.parametrize("page", ["ledger.html", "numbers.html", "landing.html"])
def test_pages_use_data_fig_slots(page):
    html = _page(page)
    assert "data-fig" in html, page
    assert "—" in html  # the em-dash placeholder until the payload lands


@pytest.mark.parametrize("page", PAGES)
def test_every_page_carries_the_share_tags(page):
    """Plan section 14: static og:title, og:description, og:image and
    twitter:card on each page, one brand card, absolute URL on the
    production host. The card has no kitchen name and no figure, so it
    cannot become false."""
    html = _page(page)
    assert 'property="og:title"' in html, page
    assert 'property="og:description"' in html, page
    assert 'content="https://bonefides.app/og.png"' in html, page
    assert '<meta name="twitter:card" content="summary_large_image">' in html, page
    url = ("https://bonefides.app/" if page == "landing.html"
           else "https://bonefides.app/" + page[:-len(".html")])
    assert f'<meta property="og:url" content="{url}">' in html, page
    assert f'<link rel="canonical" href="{url}">' in html, page


def test_robots_and_sitemap_ship_and_name_the_canonical_host():
    robots = _page("robots.txt")
    sitemap = _page("sitemap.xml")
    assert "Sitemap: https://bonefides.app/sitemap.xml" in robots
    for loc in ("https://bonefides.app/", "https://bonefides.app/explorer",
                "https://bonefides.app/tree", "https://bonefides.app/connect",
                "https://bonefides.app/ledger", "https://bonefides.app/numbers",
                "https://bonefides.app/method"):
        assert f"<loc>{loc}</loc>" in sitemap, loc
    build = open(os.path.join(os.path.dirname(UI), "vercel-app", "build.sh")).read()
    assert "ui/robots.txt" in build and "ui/sitemap.xml" in build


def test_every_page_names_the_favicon_and_build_ships_it():
    build = open(os.path.join(os.path.dirname(UI), "vercel-app", "build.sh")).read()
    for asset in ("ui/favicon.svg", "ui/favicon.ico",
                  "ui/favicon-32.png", "ui/apple-touch-icon.png"):
        assert asset in build, asset
        assert os.path.exists(os.path.join(os.path.dirname(UI), asset)), asset
    ico = open(os.path.join(UI, "favicon.ico"), "rb").read(6)
    assert ico == b"\x00\x00\x01\x00\x02\x00", "favicon.ico is not a 2-image ICO"
    for page in PAGES:
        html = _page(page)
        assert '<link rel="icon" href="/favicon.svg" type="image/svg+xml">' in html, page
        assert '<link rel="icon" href="/favicon.ico" sizes="32x32">' in html, page
        assert '<link rel="apple-touch-icon" href="/apple-touch-icon.png">' in html, page
