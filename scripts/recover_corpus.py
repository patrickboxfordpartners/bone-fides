"""Re-extract the corpus into the local store, under a hard spend cap.

The ES trial expired and took the 4,323 gate-failing moves with it (the
4,838 displayed moves survive in ui/edges.json). Recovering the rest means
re-running Mistral over the articles that produced the corpus — crawl/
seen_urls.json lists those 9,256 URLs.

This runner guarantees the bill: it prices every call from the API's own
usage counts and STOPS before cumulative spend would cross --budget-usd.
With --workers > 1 the cap can be overshot by at most the in-flight calls
(a cent or two). Every extracted article is written to crawl/corpus.sqlite
and marked in its resume ledger immediately, so stopping (or crashing)
loses nothing and a later run continues exactly where this one stopped.

Usage:
  python scripts/recover_corpus.py --workers 4            # cap $45
  python scripts/recover_corpus.py --budget-usd 10 --limit 200
  python scripts/recover_corpus.py --model mistral-small-latest

Pricing defaults are deliberately the CONSERVATIVE published ceiling for the
model family; override with --price-in/--price-out if your invoice differs.
"""
import argparse
import json
import os
import sys
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

# USD per million tokens (conservative published rates, Oct 2026):
# Large 4 sale rate is the highest published large-family number, Small 4
# the small-family number. We over-assume so the cap can never be beaten.
PRICES = {
    "large": (0.70, 2.10),
    "small": (0.15, 0.60),
}


def family(model):
    m = (model or "").lower()
    if "small" in m or "ministral" in m:
        return "small"
    return "large"


def cost_usd(model, prompt_tokens, completion_tokens, price_in=None, price_out=None):
    pin, pout = PRICES[family(model)]
    if price_in is not None:
        pin = price_in
    if price_out is not None:
        pout = price_out
    return prompt_tokens / 1_000_000 * pin + completion_tokens / 1_000_000 * pout


def partition(urls, n):
    """Split work without overlap: stride partition, stable order per worker."""
    return [urls[i::n] for i in range(n)]


class Run:
    """Shared counters and the stop flag, safe across workers."""

    def __init__(self, budget):
        self.lock = threading.Lock()
        self.budget = budget
        self.spent = 0.0
        self.fetched = 0
        self.failed = 0
        self.extracted = 0
        self.stop = threading.Event()
        self.started = time.time()

    def should_stop(self):
        with self.lock:
            return self.stop.is_set() or self.spent >= self.budget

    def charge(self, cost):
        with self.lock:
            self.spent += cost
            if self.spent >= self.budget:
                self.stop.set()

    def note(self, fetched=0, failed=0, inserted=0, msg=None):
        with self.lock:
            self.fetched += fetched
            self.failed += failed
            self.extracted += inserted
            if msg:
                print(msg, flush=True)
            if fetched and self.fetched % 25 == 0:
                rate = self.spent / max(self.fetched, 1)
                print(f"  {self.fetched} articles, {self.extracted} new edges, "
                      f"${self.spent:.3f} spent (~${rate:.4f}/article), "
                      f"{self.failed} failures, {time.time() - self.started:.0f}s elapsed",
                      flush=True)


def load_todo(urls_file):
    from src import corpus_store
    with open(urls_file) as f:
        data = json.load(f)
    urls = [u for u in (data if isinstance(data, list) else data.get("all", []))
            if isinstance(u, str) and u.startswith("http")]
    done = corpus_store.done_urls()
    todo = [u for u in urls if u not in done]
    return urls, todo


def process(run, a, urls):
    """One worker: fetch, extract, account, store. Per-thread client + db."""
    from mistralai.client.sdk import Mistral
    from src import corpus_store
    from src.es import build_edge_doc
    from src.extract import call_mistral, parse_extraction
    from src.fetch import fetch_text

    client = Mistral(api_key=os.environ["MISTRAL_API_KEY"])
    conn = corpus_store.connect()
    try:
        for i, url in enumerate(urls):
            if run.should_stop():
                return
            if a.limit and (run.fetched + run.failed) >= a.limit:
                run.stop.set()
                return
            if i:
                time.sleep(a.sleep)
            try:
                text = fetch_text(url)
            except Exception as err:
                run.note(failed=1, msg=f"fetch failed: {url} ({type(err).__name__})")
                continue
            try:
                content, usage = call_mistral(client, text, model=a.model)
            except Exception as err:
                run.note(failed=1, msg=f"call failed: {url} ({type(err).__name__}: {err})")
                continue
            # The call is billed whether or not its reply parses, so account
            # for it BEFORE touching the content.
            run.charge(cost_usd(a.model, usage["prompt_tokens"],
                                usage["completion_tokens"], a.price_in, a.price_out))
            try:
                edges = parse_extraction(json.loads(content), article_text=text)
            except Exception as err:
                # Deterministic parse failure: re-paying on a later run would
                # waste money, so ledger it as extracted-with-zero.
                corpus_store.mark_source(url, 0, conn=conn)
                run.note(failed=1, msg=f"parse failed (ledgered, 0 edges): {url} ({type(err).__name__})")
                continue
            docs = []
            for e in edges:
                e["source_url"] = url
                docs.append(build_edge_doc(e))
            inserted, _skipped = corpus_store.ingest_docs(docs, conn=conn)
            corpus_store.mark_source(url, len(docs), conn=conn)
            run.note(fetched=1, inserted=inserted)
    finally:
        conn.close()


def main(argv=None):
    p = argparse.ArgumentParser(prog="recover_corpus", description=__doc__)
    p.add_argument("--urls-file", default=os.path.join(ROOT, "crawl", "seen_urls.json"))
    p.add_argument("--model", default="mistral-large-latest")
    p.add_argument("--budget-usd", type=float, default=45.0)
    p.add_argument("--sleep", type=float, default=1.0, help="seconds between fetches per worker")
    p.add_argument("--workers", type=int, default=1)
    p.add_argument("--limit", type=int, default=0, help="stop after N articles (0 = no limit)")
    p.add_argument("--price-in", type=float, default=None)
    p.add_argument("--price-out", type=float, default=None)
    a = p.parse_args(argv)

    from src.cli import load_env
    load_env()  # .env in the repo root; real env vars win (setdefault)

    from src import corpus_store

    urls, todo = load_todo(a.urls_file)
    print(f"{len(urls)} urls, {len(urls) - len(todo)} already extracted, "
          f"{len(todo)} to go; cap ${a.budget_usd:.2f} with {a.model}, "
          f"{a.workers} worker(s)", flush=True)

    run = Run(a.budget_usd)
    parts = partition(todo, max(1, a.workers))
    threads = [threading.Thread(target=process, args=(run, a, chunk), daemon=True)
               for chunk in parts if chunk]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    stored, passing = corpus_store.counts()
    print(f"done: {run.fetched} articles fetched, {run.extracted} new edges, "
          f"{run.failed} failures; ${run.spent:.4f} spent of ${a.budget_usd:.2f}"
          + (" (stopped at cap)" if run.stop.is_set() else ""))
    print(f"store holds {stored} edges ({passing} pass the display gate)")
    print("next: python scripts/export_edges.py")


if __name__ == "__main__":
    main()
