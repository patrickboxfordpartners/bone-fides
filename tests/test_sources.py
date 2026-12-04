import textwrap
from src.sources import load_sources

def test_loads_urls_and_notes_from_reading_list(tmp_path):
    md = textwrap.dedent("""
    | # | Source | What it gives us |
    |---|--------|------------------|
    | 1 | https://sf.eater.com/2015/9/23/9389543/say-bye-to-betelnut-closing-after-20-years-in-cow-hollow | The closure. Names exec chef Alexander Ong's exit. |
    | 2 | https://example.com/article | A note here |
    """)
    p = tmp_path / "READING-LIST.md"
    p.write_text(md)
    sources = load_sources(p)
    assert len(sources) == 2
    assert sources[0]["url"].startswith("https://sf.eater.com")
    assert sources[0]["note"].startswith("The closure")
    assert "eater.com" in sources[0]["source_name"]

def test_skips_header_and_separator_rows(tmp_path):
    md = textwrap.dedent("""
    | Source | What it gives us |
    |---|---|
    """)
    p = tmp_path / "READING-LIST.md"
    p.write_text(md)
    assert load_sources(p) == []

def test_malformed_rows_are_skipped_not_fatal(tmp_path):
    md = textwrap.dedent("""
    | # | Source | What it gives us |
    |---|--------|------------------|
    | 1 | https://example.com/first | Loads fine |
    | 2 |  | missing url cell
    | 3 | no-url-here | missing url |
    | 4 | https://example.com/only-two-columns
    |   |  |
    not a table row at all
    | 5 | https://example.com/last | Also loads |
    """)
    p = tmp_path / "READING-LIST.md"
    p.write_text(md)
    sources = load_sources(p)
    assert [s["url"] for s in sources] == [
        "https://example.com/first",
        "https://example.com/last",
    ]

def test_source_word_in_first_column_is_not_treated_as_header(tmp_path):
    md = textwrap.dedent("""
    | # | Source | What it gives us |
    |---|--------|------------------|
    | Source roundup 5 | https://example.com/a | A valid data row |
    """)
    p = tmp_path / "READING-LIST.md"
    p.write_text(md)
    sources = load_sources(p)
    assert len(sources) == 1
    assert sources[0]["url"] == "https://example.com/a"
