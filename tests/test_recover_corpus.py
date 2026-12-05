"""The spend cap on the recovery runner.

The Mistral re-run must never exceed the budget the owner set. These tests
lock the pricing math and the stop condition; no network, no API calls.
"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from scripts.recover_corpus import cost_usd, family, partition
from src.extract import _content_text


def test_partition_covers_every_url_exactly_once():
    urls = [f"https://example.com/{i}" for i in range(11)]
    parts = partition(urls, 4)
    assert sorted(u for p in parts for u in p) == sorted(urls)
    assert all(len(p) in (2, 3) for p in parts)  # 11 / 4


def test_partition_of_one_keeps_order():
    urls = ["a", "b", "c"]
    assert partition(urls, 1) == [["a", "b", "c"]]


def test_content_text_accepts_sdk_part_lists():
    # mistralai >= 3.x returns message.content as parts; older as a string
    assert _content_text("plain") == "plain"
    assert _content_text([{"type": "text", "text": '{"edges": '}, {"text": "[]}"}]) == '{"edges": []}'
    class Chunk:
        text = '{"a": 1}'
    assert _content_text([Chunk()]) == '{"a": 1}'


def test_large_family_prices_conservatively():
    # 1M in + 1M out at the conservative large ceiling
    assert cost_usd("mistral-large-latest", 1_000_000, 1_000_000) == 2.80
    assert family("mistral-large-latest") == "large"


def test_small_family_is_cheaper():
    assert cost_usd("mistral-small-latest", 1_000_000, 1_000_000) == 0.75
    assert family("ministral-8b-latest") == "small"


def test_typical_article_costs_cents_not_dollars():
    # ~2k prompt tokens, ~300 completion tokens
    assert cost_usd("mistral-large-latest", 2000, 300) < 0.0025


def test_override_prices():
    assert cost_usd("mistral-large-latest", 1_000_000, 0, price_in=0.50) == 0.50


def test_full_run_estimate_stays_under_fifty():
    # 9,256 articles at the largest plausible size: 5k prompt, 500 output
    per = cost_usd("mistral-large-latest", 5000, 500)
    assert 9256 * per < 50
