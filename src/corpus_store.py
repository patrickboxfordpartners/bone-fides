"""Local write store for the lineage corpus (stdlib sqlite3).

The Elasticsearch cluster that received every ingest expired. Extraction
work is expensive (Mistral per article), so the write side now lands in a
local SQLite file that cannot expire: crawl/corpus.sqlite, scrape-run state
(gitignored, like the URL ledgers). The committed product artifact stays
ui/edges.json, derived from this store by scripts/export_edges.py.

Two tables:
  edges(source_url, edge_key UNIQUE, doc_json)
      Every extracted edge that passed the extraction gates — gate-FAILING
      moves are kept too (they are the raw material for a future widening of
      the display gate). edge_key is dossier._edge_key, so re-running an
      article or an overlapping source is idempotent.
  sources(url PRIMARY KEY, fetched_at, edge_count)
      The resume ledger: a future run skips URLs already extracted, so a
      long crawl can be stopped and restarted without paying again.

This module is NOT shipped to the Vercel function: the request path reads
ui/edges.json (src/local_index.py), never SQLite.
"""
import json
import os
import sqlite3
from datetime import datetime, timezone

_HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_PATH = os.path.join(os.path.dirname(_HERE), "crawl", "corpus.sqlite")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS edges (
    source_url TEXT NOT NULL,
    edge_key   TEXT NOT NULL UNIQUE,
    doc_json   TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sources (
    url        TEXT PRIMARY KEY,
    fetched_at TEXT NOT NULL,
    edge_count INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS edges_by_source ON edges(source_url);
"""


def edge_key(doc):
    """The dossier identity of a move: same tuple dossier._edge_key uses."""
    return json.dumps([doc.get(k) for k in
                       ("person", "from_venue", "to_venue", "role",
                        "action", "source_url")], ensure_ascii=False)


def connect(path=None):
    path = path or os.environ.get("CORPUS_DB") or DEFAULT_PATH
    os.makedirs(os.path.dirname(path), exist_ok=True)
    conn = sqlite3.connect(path, timeout=10)
    # Parallel recovery workers write concurrently; WAL + busy_timeout keep
    # them from tripping over each other's transactions.
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=10000")
    conn.executescript(_SCHEMA)
    return conn


def ingest_docs(docs, conn=None, source_url=None):
    """Store docs idempotently; returns (inserted, skipped_duplicates).

    Every doc is kept regardless of the DISPLAY gate — citation_reason
    decides what gets exported to ui/edges.json, not what gets stored."""
    own = conn is None
    conn = conn or connect()
    inserted = skipped = 0
    urls = set()
    try:
        for doc in docs:
            key = edge_key(doc)
            try:
                conn.execute(
                    "INSERT INTO edges(source_url, edge_key, doc_json) VALUES (?,?,?)",
                    (doc.get("source_url") or source_url or "", key,
                     json.dumps(doc, ensure_ascii=False)))
                inserted += 1
                urls.add(doc.get("source_url") or source_url or "")
            except sqlite3.IntegrityError:
                skipped += 1
        for url in urls:
            conn.execute(
                "INSERT OR REPLACE INTO sources(url, fetched_at, edge_count) "
                "VALUES (?,?,?)",
                (url, datetime.now(timezone.utc).isoformat(),
                 conn.execute("SELECT COUNT(*) FROM edges WHERE source_url=?",
                              (url,)).fetchone()[0]))
        conn.commit()
    finally:
        if own:
            conn.close()
    return inserted, skipped


def mark_source(url, edge_count, conn=None):
    """Record a URL as extracted (even when it yielded no moves), so a
    resume never pays for it again."""
    own = conn is None
    conn = conn or connect()
    try:
        conn.execute(
            "INSERT OR REPLACE INTO sources(url, fetched_at, edge_count) "
            "VALUES (?,?,?)", (url, datetime.now(timezone.utc).isoformat(), edge_count))
        conn.commit()
    finally:
        if own:
            conn.close()


def done_urls(conn=None):
    """URLs already extracted — the resume ledger for a future run."""
    own = conn is None
    conn = conn or connect()
    try:
        return {r[0] for r in conn.execute("SELECT url FROM sources")}
    finally:
        if own:
            conn.close()


def all_docs(conn=None):
    own = conn is None
    conn = conn or connect()
    try:
        return [json.loads(r[0]) for r in
                conn.execute("SELECT doc_json FROM edges ORDER BY rowid")]
    finally:
        if own:
            conn.close()


def counts(conn=None):
    """(stored, gate_passing) — gate passing means dossier.citation_reason."""
    from .dossier import citation_reason
    docs = all_docs(conn)
    return len(docs), sum(1 for d in docs if citation_reason(d))


def exists(path=None):
    return os.path.exists(path or os.environ.get("CORPUS_DB") or DEFAULT_PATH)


# Extraction-layer fields that make one row of a duplicate move identity
# richer than another. source_image is discovery-layer state joined at
# export, so it is carried over from whichever row has it rather than
# counted as richness (a served row with a photo is not a richer record
# than the store's fresher extraction of the same move).
_RICHNESS_FIELDS = ("date", "year", "mentor", "role", "confidence")
_CARRY_FIELDS = ("source_image",)


def _richness(doc):
    return sum(bool(doc.get(f)) for f in _RICHNESS_FIELDS)


def merge_docs(rows):
    """Collapse duplicate move identities (dossier._edge_key) to one row.

    One merge policy for both consumers — scripts/export_edges.py (the served
    corpus) and scripts/build_graph.py (the committed graph) — so the two
    artifacts cannot disagree about which row of a duplicate identity is
    current. The extraction-richest row is the base; ties go to the LATER row,
    because callers pass served rows first and store rows last (the store is
    fresher). Discovery-layer fields such as source_image are carried over
    from the other row so a richer extraction never drops a photo."""
    from .dossier import _edge_key
    best, order = {}, []
    for d in rows:
        k = _edge_key(d)
        if k not in best:
            best[k] = d
            order.append(k)
            continue
        cur = best[k]
        if _richness(d) >= _richness(cur):
            base, other = dict(d), cur
        else:
            base, other = dict(cur), d
        for f in _CARRY_FIELDS:
            if not base.get(f) and other.get(f):
                base[f] = other[f]
        best[k] = base
    return [best[k] for k in order]
