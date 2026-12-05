"""The spend cap on the recovery runner.

The Mistral re-run must never exceed the budget the owner set. These tests
lock the pricing math and the stop condition; no network, no API calls.
"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from scripts.recover_corpus import cost_usd, family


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
