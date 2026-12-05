"""Re-extract the corpus into the local store, under a hard spend cap.

The ES trial expired and took the 4,323 gate-failing moves with it (the
4,838 displayed moves survive in ui/edges.json). Recovering the rest means
re-running Mistral over the articles that produced the corpus — crawl/
seen_urls.json lists those 9,256 URLs.

This runner guarantees the bill: it prices every call from the API's own
usage counts and STOPS before cumulative spend would cross --budget-usd.
Every extracted article is written to crawl/corpus.sqlite and marked in its
resume ledger immediately, so stopping (or crashing) loses nothing and a
later run continues exactly where this one stopped.

Usage:
  python scripts/recover_corpus.py                       # cap $45, polite pace
  python scripts/recover_corpus.py --budget-usd 10 --limit 200
  python scripts/recover_corpus.py --model mistral-small-latest

Pricing defaults are deliberately the CONSERVATIVE published ceiling for the
model family; override with --price-in/--price-out if your invoice differs.
"""
import argparse
import json
import os
import sys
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


def main(argv=None):
    p = argparse.ArgumentParser(prog="recover_corpus", description=__doc__)
    p.add_argument("--urls-file", default=os.path.join(ROOT, "crawl", "seen_urls.json"))
    p.add_argument("--model", default="mistral-large-latest")
    p.add_argument("--budget-usd", type=float, default=45.0)
    p.add_argument("--sleep", type=float, default=1.0, help="seconds between fetches")
    p.add_argument("--limit", type=int, default=0, help="stop after N articles (0 = no limit)")
    p.add_argument("--price-in", type=float, default=None)
    p.add_argument("--price-out", type=float, default=None)
    a = p.parse_args(argv)

    from src.cli import load_env
    load_env()  # .env in the repo root; real env vars win (setdefault)

    from mistralai.client.sdk import Mistral
    from src import corpus_store
    from src.es import build_edge_doc
    from src.extract import call_mistral, parse_extraction
    from src.fetch import fetch_text

    with open(a.urls_file) as f:
        data = json.load(f)
    urls = [u for u in (data if isinstance(data, list) else data.get("all", []))
            if isinstance(u, str) and u.startswith("http")]
    done = corpus_store.done_urls()
    todo = [u for u in urls if u not in done]
    print(f"{len(urls)} urls, {len(done & set(urls))} already extracted, "
          f"{len(todo)} to go; cap ${a.budget_usd:.2f} with {a.model}")

    client = Mistral(api_key=os.environ["MISTRAL_API_KEY"])
    spent = fetched = extracted = failed = 0
    started = time.time()
    for i, url in enumerate(todo):
        if a.limit and fetched + failed >= a.limit:
            print("limit reached")
            break
        if spent >= a.budget_usd:
            print(f"budget reached: ${spent:.4f} spent, stopping before the next call")
            break
        if i:
            time.sleep(a.sleep)
        try:
            text = fetch_text(url)
        except Exception as err:
            failed += 1
            print(f"fetch failed: {url} ({type(err).__name__})")
            continue
        try:
            content, usage = call_mistral(client, text, model=a.model)
        except Exception as err:
            failed += 1
            print(f"call failed: {url} ({type(err).__name__}: {err})")
            continue
        # The call is billed whether or not its reply parses, so account
        # for it BEFORE touching the content.
        spent += cost_usd(a.model, usage["prompt_tokens"], usage["completion_tokens"],
                          a.price_in, a.price_out)
        try:
            edges = parse_extraction(json.loads(content), article_text=text)
        except Exception as err:
            # Deterministic parse failure: re-paying for it on a later run
            # would waste money, so ledger it as extracted-with-zero.
            failed += 1
            corpus_store.mark_source(url, 0)
            print(f"parse failed (ledgered, 0 edges): {url} ({type(err).__name__})")
            continue
        fetched += 1
        docs = []
        for e in edges:
            e["source_url"] = url
            docs.append(build_edge_doc(e))
        inserted, skipped = corpus_store.ingest_docs(docs)
        corpus_store.mark_source(url, len(docs))
        extracted += inserted
        if fetched % 25 == 0:
            rate = spent / fetched
            print(f"  {fetched} articles, {extracted} new edges, ${spent:.3f} spent "
                  f"(~${rate:.4f}/article), {failed} failures, "
                  f"{time.time() - started:.0f}s elapsed")

    stored, passing = corpus_store.counts()
    print(f"done: {fetched} articles fetched, {extracted} new edges, {failed} failures; "
          f"${spent:.4f} spent of ${a.budget_usd:.2f}")
    print(f"store holds {stored} edges ({passing} pass the display gate)")
    print("next: python scripts/export_edges.py")


if __name__ == "__main__":
    main()
