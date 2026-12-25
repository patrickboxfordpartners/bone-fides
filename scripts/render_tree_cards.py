"""One share card per ledger kitchen (plan section 14, the later route).

A crawler cannot run JavaScript, so a shared tree needs og:image tags that
vary by kitchen. This script renders a 1200x630 PNG of each ledger
kitchen's tree with headless Chrome, uploads the PNGs to the venue-photos
Blob store, and writes ui/tree_cards.json — the map the /api/tree-card
endpoint reads when a crawler fetches /tree?k=<slug>.

Honesty rules the design (plan section 14: "a card that states a reach
figure becomes false when the graph changes, unless the same script run
makes the card again"):

- The cards render from the COMMITTED ui/graph.json, the exact file the
  deployed API serves — never the live index — so a card cannot state a
  figure the site does not.
- The map keeps a kitchen's URL only while its name, reach and starred
  count AND the fingerprint of its drawn tree (descendant names and
  stars, plus the template version) are unchanged. A kitchen whose card
  changed keeps no card until this script runs again, and the endpoint
  falls back to the brand card, which carries no figure at all. A
  failed or skipped upload leaves the kitchen in the map with a null
  URL — the same brand-card fallback, never a missing entry.
- Card URLs are versioned by the graph's built_at, so a re-render is a
  new URL and no long-cached copy can stay stale.

Incremental by default: only kitchens without a current card render.
--all re-renders every ledger kitchen. Needs the Vercel CLI logged in
(the publish_venue_images OIDC mint); --no-upload renders without
publishing (urls stay null).

    .venv/bin/python scripts/render_tree_cards.py [--only <slug>] [--all]
                                                   [--limit N] [--no-upload]
"""
import argparse
import hashlib
import json
import math
import os
import subprocess
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
sys.path.insert(0, os.path.join(BASE, "scripts"))
from src.cli import load_env  # noqa: E402

load_env(os.path.join(BASE, ".env"))

from src import graph  # noqa: E402
import publish_venue_images as blob  # noqa: E402

GRAPH = os.path.join(BASE, "ui", "graph.json")
OUT = os.path.join(BASE, "ui", "tree_cards.json")
CARD_PREFIX = "tree-cards"
SITE = "https://bonefides.app"
BRAND_CARD = SITE + "/og.png"

CHROME = os.environ.get("CHROME_BIN") or "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"

# (name, reach, starred) is everything a card states; the map keeps a URL
# only while all three are unchanged.
FIGURE_KEYS = ("name", "reach", "starred")


# ── the drawing: every node a dot, starred kitchens named ──────────────

def ring_svg(t):
    """The tree drawn like the share-card mockup: three rings, one dot per
    kitchen at its real generation, starred kitchens named in gold, each
    branch the same cited move the outline shows."""
    CX, CY = 850, 315
    RADII = [136, 238, 264]
    parts = []
    for r in RADII:
        parts.append('<circle class="guide" cx="%d" cy="%d" r="%d"/>' % (CX, CY, r))

    def size(n):
        return 1 + sum(size(c) for c in (n.get("children") or []))

    kids = t.get("children") or []
    total = sum(size(c) for c in kids) or 1

    def polar(theta, gen):
        return (CX + RADII[gen] * math.cos(theta),
                CY + RADII[gen] * math.sin(theta))

    labels = []  # (theta, radius) already used, to nudge neighbours apart

    def label(n, gen, theta):
        name = n.get("name") or ""
        stars = min(n.get("stars") or 0, 3)
        if not name or not stars:
            return
        r = RADII[gen] + 12
        for bump in (0, 16, 32):
            rr = r + bump
            clash = any(abs(theta - t2) < 0.12 and abs(rr - r2) < 8
                        for t2, r2 in labels)
            if not clash:
                labels.append((theta, rr))
                break
        else:
            return
        x = CX + rr * math.cos(theta)
        y = CY + rr * math.sin(theta) + 4
        c = math.cos(theta)
        anchor = "start" if c > 0.3 else ("end" if c < -0.3 else "middle")
        parts.append('<text class="lab star" x="%.1f" y="%.1f" '
                     'text-anchor="%s">%s<tspan class="s" dx="7">%s</tspan></text>'
                     % (x, y, anchor, _esc(name), "★" * stars))

    def edge(p, q, gold):
        mx, my = (p[0] + q[0]) / 2, (p[1] + q[1]) / 2
        bx, by = CX + (mx - CX) * 1.06, CY + (my - CY) * 1.06
        parts.append('<path class="e%s" pathLength="1" d="M%.1f,%.1f Q%.1f,%.1f '
                     '%.1f,%.1f"/>' % (" s" if gold else "", p[0], p[1], bx, by,
                                       q[0], q[1]))

    def place(n, gen, start, span, parent_p):
        theta = start + span / 2
        p = polar(theta, gen)
        edge(parent_p, p, bool(n.get("stars")))
        parts.append('<circle class="dot%s" cx="%.1f" cy="%.1f" r="%.1f"/>'
                     % (" star" if n.get("stars") else "", p[0], p[1],
                        [2.8, 2.4, 2.2][min(gen, 2)]))
        label(n, gen, theta)
        kids2 = n.get("children") or []
        if kids2 and gen < 2:
            tot = sum(size(c) for c in kids2) or 1
            acc = start
            for c in kids2:
                cspan = span * size(c) / tot
                place(c, gen + 1, acc, cspan, p)
                acc += cspan

    root_p = (CX, CY)
    parts.append('<circle class="rootdisc" cx="%d" cy="%d" r="20"/>' % (CX, CY))
    parts.append('<circle class="rootdot" cx="%d" cy="%d" r="6"/>' % (CX, CY))
    acc = 0.0
    for c in kids:
        span = 2 * math.pi * size(c) / total
        place(c, 0, acc, span, root_p)
        acc += span
    return "\n    ".join(parts)


def _esc(s):
    return (str(s).replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;").replace('"', "&quot;"))


# ── the card page: mockup share-card layout, figures from the payload ────

CARD_HTML = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>%(name)s — family tree</title>
<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin><link href="https://fonts.googleapis.com/css2?family=Fraunces:ital,opsz,wght@0,9..144,300..900;1,9..144,300..900&display=swap" rel="stylesheet">
<style>
:root{--bg:#171310;--bg2:#1f1a15;--ink:#efe6d3;--dim:#9b8f7c;--faint:rgba(239,230,211,.14);
  --accent:#d08152;--gold:#c2a05a;--stargold:#efd9a0;}
*{box-sizing:border-box;margin:0;padding:0}
html{-webkit-font-smoothing:antialiased}
body{margin:0;background:var(--bg);font-family:'Fraunces',Georgia,serif;font-weight:350}
.frame{position:relative;overflow:hidden;width:1200px;height:630px;background:var(--bg)}
.card{position:absolute;inset:0;background:linear-gradient(180deg,rgba(208,129,82,.06),transparent 360px)}
.wordmark{font-size:26px;font-weight:560;letter-spacing:.01em;color:#efe6d3;display:inline-flex;align-items:baseline;gap:7px;line-height:1}
.wordmark em{color:var(--accent);font-style:italic;font-weight:500}
.card .txt{position:absolute;left:64px;top:56px;width:560px}
.card h1{font-size:54px;line-height:1.05;font-weight:380;letter-spacing:-.012em;margin-top:62px;color:#efe6d3;text-wrap:balance}
.card .claim{font-size:23px;line-height:1.45;color:var(--dim);font-weight:350;margin-top:22px;width:520px}
.card .claim b{color:var(--accent);font-weight:480;font-variant-numeric:tabular-nums}
.card .claim b.s{color:var(--stargold)}
.card .kick2{position:absolute;left:64px;top:126px;font-size:13px}
.kicker{font-size:10.5px;letter-spacing:.3em;text-transform:uppercase;color:var(--gold)}
.card .foot{position:absolute;left:64px;bottom:46px;font-size:13.5px;letter-spacing:.02em;color:var(--dim)}
.graph{position:absolute;inset:0}
.graph text{font-family:'Fraunces',Georgia,serif}
.guide{fill:none;stroke:var(--faint)}
.e{fill:none;stroke:var(--dim);stroke-width:1;stroke-linecap:round}
.e.s{stroke:var(--gold)}
.dot{fill:var(--accent)}
.dot.star{fill:var(--stargold)}
.rootdisc{fill:var(--bg2);stroke:var(--accent);stroke-width:1.4}
.rootdot{fill:var(--accent)}
.lab{font-size:12.5px;fill:var(--stargold);font-weight:560;paint-order:stroke;stroke:var(--bg);stroke-width:4px;stroke-linejoin:round}
.lab .s{letter-spacing:.08em}
</style>
</head>
<body>
<div class="frame">
<div class="card">
<svg class="graph" viewBox="0 0 1200 630" width="1200" height="630">
    %(svg)s
</svg>
<div class="txt">
    <span class="wordmark">Bone <em>Fides</em></span>
    <h1>%(name)s</h1>
    <p class="claim">%(claim)s</p>
  </div>
  <p class="kicker kick2">Family tree &middot; San Francisco</p>
  <p class="foot">%(site)s</p>
</div>
</div>
</body>
</html>
"""


def claim(summary):
    """The card's stated figures, adapting to an unstarred tree: a kitchen
    with no Michelin stars among its branches says so by omitting the
    sentence, not by asserting a zero."""
    reach = "{:,}".format(summary["reach"])
    if summary["starred"]:
        stars = ' <b class="s">%s</b> of them Michelin-starred.' % \
                "{:,}".format(summary["starred"])
    else:
        stars = ""
    return ('<b>%s</b> kitchens within three cited moves.%s '
            'Every branch is a cited move by a named person.'
            % (reach, stars))


def card_page(t):
    """The card's HTML: name and figures from the tree payload, the drawing
    beside them, the kitchen's name set large on the card itself — a share
    must say whose tree it is. Nothing typed."""
    return CARD_HTML % {
        "name": _esc(t["root"]["name"]),
        "svg": ring_svg(t),
        "claim": claim(t["summary"]),
        "site": SITE,
    }


# Bumped whenever the card template or the drawing changes, so kept cards
# re-render instead of serving the old design forever.
TEMPLATE_VERSION = "3"


def tree_fingerprint(t):
    """A hash of exactly what the card draws: the kitchen's name and the
    claim's figures, plus every drawn node's name and stars, recursively,
    plus the site host printed on the card. The drawing prints descendant
    names — renaming a starred descendant or changing a star rating must
    re-render the card even when the root's own figures hold, and a domain
    change (SITE) must too. Bookings and citations never appear on the
    card, so they must not churn the fingerprint."""
    def node(n):
        return [n.get("name"), min(n.get("stars") or 0, 3),
                [node(c) for c in (n.get("children") or [])]]
    s = t.get("summary") or {}
    # the tree payload keeps its first generation at t["children"], beside
    # the root — hashing the root alone would miss every drawn label
    body = json.dumps([node(t.get("root") or {}),
                       [node(c) for c in (t.get("children") or [])]],
                      sort_keys=True, ensure_ascii=False)
    body += "|%s|%s|%s|%s" % (s.get("reach"), s.get("starred"), SITE,
                               TEMPLATE_VERSION)
    return hashlib.sha256(body.encode("utf-8")).hexdigest()[:16]


def render_png(html_path, png_path):
    """Screenshot one card with headless Chrome. --virtual-time-budget lets
    the webfont load before the shot is taken."""
    if not os.path.exists(CHROME):
        raise SystemExit("headless Chrome not found at %r — set CHROME_BIN" % CHROME)
    subprocess.run([CHROME, "--headless=new", "--disable-gpu", "--hide-scrollbars",
                    "--window-size=1200,630", "--virtual-time-budget=8000",
                    "--screenshot=" + png_path, "file://" + html_path],
                   check=True, capture_output=True, timeout=60)
    if not os.path.exists(png_path) or os.path.getsize(png_path) < 5000:
        raise SystemExit("screenshot missing or suspiciously small: %s" % png_path)


# ── the plan: which kitchens need a card, which keep the one they have ────

def read_map():
    try:
        with open(OUT, encoding="utf-8") as f:
            d = json.load(f)
        if d.get("v") == 1:
            return d
    except (OSError, ValueError):
        pass
    return {"v": 1, "built_at": None, "cards": {}}


def card_plan(entries, old_cards, force_all=False):
    """Split the ledger into (todo, keep). A kitchen keeps its existing
    card only while every figure the claim states (name, reach, starred)
    AND the fingerprint of the drawn tree are unchanged and it has a URL —
    the fingerprint covers what the drawing shows, so a renamed descendant
    or a changed star rating re-renders even when the root figures hold."""
    todo, keep = [], {}
    for slug, figs, fp in entries:
        prev = old_cards.get(slug)
        fresh = (prev and not force_all
                 and all(prev.get(k) == v for k, v in figs.items())
                 and prev.get("tree") == fp and prev.get("url"))
        if fresh:
            keep[slug] = dict(prev)
        else:
            todo.append((slug, figs, fp))
    return todo, keep


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--only", help="render a single kitchen by slug")
    ap.add_argument("--limit", type=int, help="render at most N cards")
    ap.add_argument("--all", action="store_true",
                    help="re-render every ledger kitchen, not only changed ones")
    ap.add_argument("--no-upload", action="store_true",
                    help="render locally without publishing to the store")
    ap.add_argument("--out", help="keep the rendered PNGs in this directory")
    a = ap.parse_args(argv)

    g = graph.load(GRAPH)
    with open(GRAPH, encoding="utf-8") as f:
        built_at = json.load(f)["built_at"]
    led = graph.ledger(g)
    rows = led["kitchens"]
    old = read_map()
    entries = []
    for row in rows:
        t = graph.tree(g, row["kitchen"]["slug"], depth=3,
                       direction="down", booking=None)
        entries.append((row["kitchen"]["slug"],
                        {"name": row["kitchen"]["name"],
                         "reach": row["reach"], "starred": row["starred"]},
                        tree_fingerprint(t) if t else None))
    todo, keep = card_plan(entries, old.get("cards") or {}, force_all=a.all)
    if a.only:
        # force the named kitchen to render even if its card looks fresh;
        # every other kitchen's entry in the map is covered below
        named = [(s, f, fp) for s, f, fp in entries if s == a.only]
        if not named:
            print("no ledger kitchen %r" % a.only)
            return 1
        keep = {s: v for s, v in keep.items() if s != a.only}
        todo = named
    if a.limit:
        todo = todo[:a.limit]

    print("%d ledger kitchens: %d current, %d to render"
          % (len(rows), len(keep), len(todo)))

    token = None
    if not a.no_upload:
        token = blob.resolve_token()
        store_id = os.environ.get("BLOB_STORE_ID", blob.DEFAULT_STORE_ID)

    # EVERY ledger kitchen enters the map now, with its current figures
    # and no URL — whatever --only or --limit did to the render queue. A
    # failed, skipped or out-of-scope upload must leave the promised
    # brand-card fallback, never a missing entry (which would fail the
    # committed-map test). keep and made overwrite these nulls below.
    pending = {slug: dict(figs, tree=fp, url=None) for slug, figs, fp in entries}
    made, failed = {}, []
    tmp_ctx = tempfile.TemporaryDirectory(prefix="bf-cards-")
    tmp = a.out or tmp_ctx.name
    if a.out:
        os.makedirs(tmp, exist_ok=True)
    try:
        for n, (slug, figs, fp) in enumerate(todo, 1):
            try:
                t = graph.tree(g, slug, depth=3, direction="down", booking=None)
                if t is None:
                    raise RuntimeError("unresolved")
                html_path = os.path.join(tmp, slug + ".html")
                png = os.path.join(tmp, slug + ".png")
                page = card_page(t)
                with open(html_path, "w", encoding="utf-8") as f:
                    f.write(page)
                render_png(html_path, png)
                # the URL versions the card's CONTENT: a same-day rebuild
                # with changed figures must not reuse a cached URL, and a
                # template change must not serve last week's design
                digest = hashlib.sha256(page.encode("utf-8")).hexdigest()[:16]
                url = None
                if not a.no_upload:
                    url = blob.upload(token, store_id,
                                      "%s/%s-%s.png" % (CARD_PREFIX, slug,
                                                        digest), png)
                made[slug] = dict(figs, tree=fp, url=url)
                print("  [%d/%d] %s -> %s" % (n, len(todo), slug,
                                             url or "(local only)"))
            except Exception as exc:  # a failed card must not fail the map
                failed.append((slug, str(exc)))
                print("  [%d/%d] %s FAILED: %s" % (n, len(todo), slug, exc))
    finally:
        tmp_ctx.cleanup()

    # pending first (every kitchen, null url), then keep (a fresh card's
    # URL wins), then made (this run's uploads): the map is complete by
    # construction, whatever the render queue did
    cards = {}
    cards.update(pending)
    cards.update(keep)
    cards.update(made)
    out = {"v": 1, "built_at": built_at,
           "brand": BRAND_CARD, "cards": cards}
    tmp = OUT + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(out, f, indent=1, ensure_ascii=False, sort_keys=True)
        f.write("\n")
    os.replace(tmp, OUT)
    print("wrote %s (%d cards, %d rendered, %d failed)"
          % (OUT, len(cards), len(made), len(failed)))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
