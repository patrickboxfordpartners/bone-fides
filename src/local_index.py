"""In-memory lineage index: the bone-fides-edges corpus served from a file.

The Elasticsearch trial cluster that held the corpus expired. The corpus was
accumulated once and is read-only at request time, so a hosted search cluster
is not needed: ui/edges.json (rebuilt by scripts/export_edges.py) holds every
cited move, and this module answers the exact Elasticsearch requests
src/dossier.py and src/es_query.py send, with the same response shapes.

Supported request shapes (anything else raises UnsupportedQuery, which
dispatch() already turns into its index_unreachable / 500 paths, so an
unhandled shape fails loudly instead of returning wrong rows):

  - retriever.rrf over standard retrievers (find_edges); a sparse_vector
    retriever contributes nothing (there is no embedding model here), so the
    ranking is the fuzzy keyword leg alone, which find_edges already uses as
    its fallback when ES inference is down;
  - retriever.standard (find_edges' keyword-only retry);
  - query: bool.should of match (with fuzziness), bool.filter of terms,
    bool.must_not of exists, wildcard (case_insensitive);
  - post_filter: term, or bool.filter of terms;
  - aggs: terms, filter.exists, cardinality, composite (one terms source);
  - size, _source;
  - count().

Scoring is BM25 per field (k1=1.2, b=0.75) summed across the bool.should
clauses, with Elasticsearch's AUTO fuzziness (0 edits up to 2 chars, 1 up
to 5, else 2) and a fuzzy-match discount, so names, venues and quote words
rank the way the hosted index ranked them for keyword queries.
"""
import json
import math
import os
import re
import unicodedata

_HERE = os.path.dirname(os.path.abspath(__file__))
_REPO_UI = os.path.join(os.path.dirname(_HERE), "ui")

K1, B = 1.2, 0.75


class UnsupportedQuery(ValueError):
    """A request shape this index does not implement."""


def edges_path():
    """Beside this module in the Vercel bundle, ui/ in a checkout."""
    bundled = os.path.join(_HERE, "edges.json")
    return bundled if os.path.exists(bundled) else os.path.join(_REPO_UI, "edges.json")


def _fold(s):
    s = unicodedata.normalize("NFKD", s or "")
    s = "".join(c for c in s if not unicodedata.combining(c))
    return s.lower().replace("’", "'").replace("'", "")


def tokens(s):
    return re.findall(r"[a-z0-9]+", _fold(s))


def _auto_edits(term):
    n = len(term)
    return 0 if n <= 2 else 1 if n <= 5 else 2


def _edit_distance(a, b, limit):
    """Damerau-Levenshtein (optimal string alignment), early exit past limit."""
    if abs(len(a) - len(b)) > limit:
        return limit + 1
    prev2, prev = None, list(range(len(b) + 1))
    for i in range(1, len(a) + 1):
        cur = [i] + [0] * len(b)
        best = cur[0]
        for j in range(1, len(b) + 1):
            cost = 0 if a[i - 1] == b[j - 1] else 1
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + cost)
            if (prev2 is not None and i > 1 and j > 1
                    and a[i - 1] == b[j - 2] and a[i - 2] == b[j - 1]):
                cur[j] = min(cur[j], prev2[j - 2] + 1)
            best = min(best, cur[j])
        if best > limit:
            return limit + 1
        prev2, prev = prev, cur
    return prev[-1]


def _field(name):
    """"person.keyword" -> "person": every field here is stored once."""
    return name[:-len(".keyword")] if name.endswith(".keyword") else name


def _values(doc, field):
    v = doc.get(_field(field))
    if v is None or v == "" or v == []:
        return []
    return v if isinstance(v, list) else [v]


class _FieldIndex:
    """Inverted index for one text field: term -> {doc_id: tf}."""

    def __init__(self, docs, field):
        self.postings, self.lengths = {}, []
        for i, d in enumerate(docs):
            toks = tokens(d.get(field) or "")
            self.lengths.append(len(toks))
            for t in toks:
                p = self.postings.setdefault(t, {})
                p[i] = p.get(i, 0) + 1
        self.n = len(docs)
        self.avgdl = (sum(self.lengths) / self.n) if self.n else 0.0
        self._expand_cache = {}

    def _expand(self, term, edits):
        key = (term, edits)
        hit = self._expand_cache.get(key)
        if hit is not None:
            return hit
        out = []
        if edits == 0:
            if term in self.postings:
                out.append((term, 0))
        else:
            for cand in self.postings:
                if abs(len(cand) - len(term)) > edits:
                    continue
                d = 0 if cand == term else _edit_distance(term, cand, edits)
                if d <= edits:
                    out.append((cand, d))
        if len(self._expand_cache) >= 4096:
            self._expand_cache.pop(next(iter(self._expand_cache)))
        self._expand_cache[key] = out
        return out

    def score(self, query, fuzzy):
        """{doc_id: bm25} for a match query (OR over query terms)."""
        scores = {}
        for qt in tokens(query):
            edits = _auto_edits(qt) if fuzzy else 0
            best = {}
            for term, dist in self._expand(qt, edits):
                post = self.postings[term]
                idf = math.log(1 + (self.n - len(post) + 0.5) / (len(post) + 0.5))
                discount = 1.0 - dist / max(len(qt), 1)
                for doc, tf in post.items():
                    dl = self.lengths[doc]
                    norm = tf * (K1 + 1) / (tf + K1 * (1 - B + B * dl / (self.avgdl or 1)))
                    s = idf * norm * discount
                    if s > best.get(doc, 0.0):
                        best[doc] = s
            for doc, s in best.items():
                scores[doc] = scores.get(doc, 0.0) + s
        return scores


class LocalIndex:
    """Read-only stand-in for the Elasticsearch client dossier.py uses."""

    def __init__(self, docs):
        self.docs = docs
        self._text = {}

    @classmethod
    def from_file(cls, path=None):
        with open(path or edges_path()) as f:
            data = json.load(f)
        return cls(data["docs"] if isinstance(data, dict) else data)

    # ---- the client surface dossier.py calls ----

    def count(self, index=None, body=None):
        if body:
            raise UnsupportedQuery("count with a body")
        return {"count": len(self.docs)}

    def index(self, *args, **kwargs):
        raise UnsupportedQuery("the local index is read-only")

    def search(self, index=None, body=None, **kwargs):
        body = dict(body or {})
        size = body.get("size", 10)
        if "retriever" in body:
            ranked = self._retriever(body["retriever"])
        elif "query" in body:
            ranked = self._query(body["query"])
        else:
            ranked = [(i, 1.0) for i in range(len(self.docs))]
        if "post_filter" in body:
            keep = self._filter_set(body["post_filter"])
            ranked = [(i, s) for i, s in ranked if i in keep]
        matched = [i for i, _ in ranked]
        resp = {"hits": {"total": {"value": len(ranked), "relation": "eq"},
                         "hits": [self._hit(i, s, body.get("_source"))
                                  for i, s in ranked[:size]]}}
        if "aggs" in body or "aggregations" in body:
            aggs = body.get("aggs") or body.get("aggregations")
            resp["aggregations"] = {name: self._agg(spec, matched)
                                    for name, spec in aggs.items()}
        return resp

    # ---- retrieval ----

    def _retriever(self, r):
        if "standard" in r:
            return self._query(r["standard"].get("query") or {"match_all": {}})
        if "rrf" in r:
            rrf = r["rrf"]
            k = rrf.get("rank_constant", 60)
            window = rrf.get("rank_window_size", 50)
            fused = {}
            for sub in rrf.get("retrievers", []):
                std = sub.get("standard", {})
                q = std.get("query", {})
                if "sparse_vector" in q:
                    continue  # no embedding model locally: keyword leg only
                for rank, (i, _) in enumerate(self._retriever(sub)[:window], 1):
                    fused[i] = fused.get(i, 0.0) + 1.0 / (k + rank)
            return sorted(fused.items(), key=lambda x: (-x[1], x[0]))
        raise UnsupportedQuery(f"retriever {sorted(r)}")

    def _text_index(self, field):
        fi = self._text.get(field)
        if fi is None:
            fi = self._text[field] = _FieldIndex(self.docs, field)
        return fi

    def _query(self, q):
        if "match_all" in q:
            return [(i, 1.0) for i in range(len(self.docs))]
        if "match" in q:
            scores = self._match(q["match"])
            return sorted(scores.items(), key=lambda x: (-x[1], x[0]))
        if "wildcard" in q:
            (field, spec), = q["wildcard"].items()
            keep = self._wildcard(field, spec)
            return [(i, 1.0) for i in sorted(keep)]
        if "bool" in q:
            return self._bool(q["bool"])
        if "term" in q or "terms" in q or "exists" in q:
            return [(i, 1.0) for i in sorted(self._filter_set(q))]
        raise UnsupportedQuery(f"query {sorted(q)}")

    def _match(self, m):
        (field, spec), = m.items()
        if isinstance(spec, dict):
            text, fuzzy = spec.get("query", ""), spec.get("fuzziness") == "AUTO"
        else:
            text, fuzzy = spec, False
        return self._text_index(field).score(str(text), fuzzy)

    def _bool(self, b):
        unknown = set(b) - {"should", "filter", "must", "must_not", "minimum_should_match"}
        if unknown:
            raise UnsupportedQuery(f"bool {sorted(unknown)}")
        scores = None
        for clause in _as_list(b.get("should")):
            s = dict(self._query(clause))
            if scores is None:
                scores = s
            else:
                for i, v in s.items():
                    scores[i] = scores.get(i, 0.0) + v
        for clause in _as_list(b.get("must")):
            s = dict(self._query(clause))
            scores = s if scores is None else {
                i: scores[i] + s[i] for i in scores if i in s}
        if scores is None:
            scores = {i: 1.0 for i in range(len(self.docs))}
        for clause in _as_list(b.get("filter")):
            keep = self._filter_set(clause)
            scores = {i: v for i, v in scores.items() if i in keep}
        for clause in _as_list(b.get("must_not")):
            drop = self._filter_set(clause)
            scores = {i: v for i, v in scores.items() if i not in drop}
        return sorted(scores.items(), key=lambda x: (-x[1], x[0]))

    def _filter_set(self, f):
        if "term" in f:
            (field, val), = f["term"].items()
            val = val.get("value") if isinstance(val, dict) else val
            return {i for i, d in enumerate(self.docs) if val in _values(d, field)}
        if "terms" in f:
            (field, vals), = f["terms"].items()
            want = set(vals)
            return {i for i, d in enumerate(self.docs)
                    if want.intersection(_values(d, field))}
        if "exists" in f:
            field = f["exists"]["field"]
            return {i for i, d in enumerate(self.docs) if _values(d, field)}
        if "bool" in f:
            return {i for i, _ in self._bool(f["bool"])}
        if "wildcard" in f:
            (field, spec), = f["wildcard"].items()
            return self._wildcard(field, spec)
        raise UnsupportedQuery(f"filter {sorted(f)}")

    def _wildcard(self, field, spec):
        pattern = spec.get("value", "") if isinstance(spec, dict) else spec
        flags = re.I if isinstance(spec, dict) and spec.get("case_insensitive") else 0
        rx = re.compile("^" + "".join(
            ".*" if c == "*" else "." if c == "?" else re.escape(c)
            for c in pattern) + "$", flags | re.S)
        return {i for i, d in enumerate(self.docs)
                if any(rx.match(str(v)) for v in _values(d, field))}

    # ---- responses ----

    def _hit(self, i, score, source_spec):
        doc = self.docs[i]
        if isinstance(source_spec, list):
            src = {k: doc.get(k) for k in source_spec if k in doc}
        else:
            src = dict(doc)
        return {"_id": str(i), "_score": score, "_source": src}

    def _agg(self, spec, matched):
        if "terms" in spec:
            t = spec["terms"]
            counts = {}
            for i in matched:
                for v in _values(self.docs[i], t["field"]):
                    counts[v] = counts.get(v, 0) + 1
            top = sorted(counts.items(), key=lambda x: (-x[1], str(x[0])))
            return {"buckets": [{"key": k, "doc_count": n}
                                for k, n in top[:t.get("size", 10)]]}
        if "filter" in spec:
            keep = self._filter_set(spec["filter"])
            return {"doc_count": sum(1 for i in matched if i in keep)}
        if "cardinality" in spec:
            field = spec["cardinality"]["field"]
            seen = set()
            for i in matched:
                seen.update(_values(self.docs[i], field))
            return {"value": len(seen)}
        if "composite" in spec:
            comp = spec["composite"]
            (src,), = [comp["sources"]]
            (name, s), = src.items()
            field = s["terms"]["field"]
            counts = {}
            for i in matched:
                for v in _values(self.docs[i], field):
                    counts[v] = counts.get(v, 0) + 1
            keys = sorted(counts, key=str)
            after = (comp.get("after") or {}).get(name)
            if after is not None:
                keys = [k for k in keys if str(k) > str(after)]
            page = keys[:comp.get("size", 10)]
            out = {"buckets": [{"key": {name: k}, "doc_count": counts[k]} for k in page]}
            if len(keys) > len(page) and page:
                out["after_key"] = {name: page[-1]}
            return out
        raise UnsupportedQuery(f"aggregation {sorted(spec)}")


def _as_list(x):
    if x is None:
        return []
    return x if isinstance(x, list) else [x]


_SHARED = {"index": None}


def make_local_client():
    """One loaded index per process (a warm Vercel instance reuses it)."""
    if _SHARED["index"] is None:
        _SHARED["index"] = LocalIndex.from_file()
    return _SHARED["index"]
