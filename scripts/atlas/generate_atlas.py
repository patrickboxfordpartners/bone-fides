#!/usr/bin/env python3
"""
Atlas generator — works for any repository.

Regenerates auto-generated atlas files:
  - docs/atlas/repo-map.md              (directory tree, entrypoints, file stats)
  - docs/atlas/08_CHANGELOG_RECENT.md  (git log summary)

Usage:
  python3 scripts/atlas/generate_atlas.py --write   # Write files (default)
  python3 scripts/atlas/generate_atlas.py --check    # Exit non-zero if stale

Customization:
  Edit the CONFIGURATION section below to match your repository.
"""
from __future__ import annotations

import argparse
import os
import posixpath
import subprocess
import sys
from collections import Counter
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
ATLAS_DIR = REPO_ROOT / "docs" / "atlas"
# Fixed repository name, not the checkout folder: a clone under any other
# directory must produce the identical map.
REPO_NAME = "bone-fides"

# ============================================================================
# CONFIGURATION — Customize this section for your repository
# ============================================================================

# Directories/files to exclude (matched by exact path segment, NOT substring).
# Each entry is compared against individual directory names in the path.
IGNORE_NAMES = {
    ".git", "node_modules", "__pycache__", ".build", "DerivedData",
    ".DS_Store", "Pods", "build", "dist", ".next", ".nuxt", ".output",
    ".venv", "venv", ".env", ".tox", ".mypy_cache", ".pytest_cache",
    ".ruff_cache", "coverage", ".nyc_output", ".turbo", ".cache",
    "target", "obj", ".gradle", ".idea", ".vscode",
    ".beads", ".swiftpm", "Assets.xcassets",
    # bone-fides: tool-state dirs + the scraped photography cache (~1,638 files)
    ".gstack", ".superpowers", ".vercel", "venue-images",
    # bone-fides: the Vercel-twin secrets file (untracked, never committed)
    ".env.local",
}

# Directory annotations — map directory names to short descriptions.
# Set value to None to skip annotation. Add your own for key directories.
TREE_ANNOTATIONS: dict[str, str | None] = {
    "src": "Shared library: ES client, Mistral extraction, venue identity, facets",
    "ui": "Local server twin (server.py) + explorer/landing/method pages + data snapshots",
    "vercel-app": "Vercel serverless twin, synced from ui/ by build.sh; handler lives in api/",
    "tests": "Hermetic tests: twin parity, review regressions, no live network",
    "docs": "In-repo docs, including this atlas",
    "scripts": "Dev tooling (atlas generator)",
}

# Entrypoint file names to detect (matched by filename only)
ENTRYPOINT_NAMES = {
    # Python
    "main.py", "app.py", "manage.py", "wsgi.py", "asgi.py", "__main__.py",
    "cli.py", "server.py",
    # JavaScript/TypeScript
    "index.js", "index.ts", "index.tsx", "main.js", "main.ts", "main.tsx",
    "app.js", "app.ts", "app.tsx", "server.js", "server.ts",
    # Go
    "main.go",
    # Rust
    "main.rs", "lib.rs",
    # Swift
    "main.swift",
    # Ruby
    "config.ru", "Rakefile",
    # Java/Kotlin
    "Application.java", "App.java", "Main.java", "Application.kt", "App.kt",
    # C/C++
    "main.c", "main.cpp", "main.cc",
    # C#
    "Program.cs",
    # PHP
    "index.php", "artisan",
    # Elixir
    "mix.exs",
    # Dart
    "main.dart",
}

# Entrypoint path patterns — match against relative path (e.g., "cmd/*/main.go")
# Uses simple fnmatch-style matching against the relative path from repo root.
ENTRYPOINT_PATH_PATTERNS: dict[str, str] = {
    "cmd/*/main.go": "Go command entry point",
    "cmd/main.go": "Go command entry point",
    "src/main.rs": "Rust binary entry point",
    "src/lib.rs": "Rust library entry point",
    # bone-fides: a filename rule for search.py would also flag src/search.py
    # (the web-search provider chain, not an entry point), so match by path.
    "vercel-app/api/search.py": "Vercel serverless handler (HTTP entry point)",
    "ui/geocode.py": "Offline geocoding utility script",
}

# Patterns to search for in file content (for annotation-based entrypoint detection)
ENTRYPOINT_CONTENT_MARKERS = {
    "@main": "Entry point (@main)",                       # Swift
    "@SpringBootApplication": "Spring Boot entry point",  # Java/Kotlin
    "func main()": "Go entry point",                      # Go
    "fn main()": "Rust entry point",                      # Rust
}

# Conventional commit prefixes → category names (supports `feat!:` breaking syntax)
CONVENTIONAL_COMMITS = {
    "feat": "Features",
    "fix": "Bug Fixes",
    "refactor": "Refactoring",
    "docs": "Documentation",
    "ci": "CI/CD",
    "build": "Build",
    "chore": "Chores",
    "test": "Tests",
    "perf": "Performance",
    "style": "Style",
}

# Max tree depth (increase for flatter repos, decrease for deep nesting)
MAX_TREE_DEPTH = 3

# Changelog: render the most recent N non-merge commits (count-anchored so
# regeneration is a pure function of the git ref, not the wall clock).
CHANGELOG_COMMIT_COUNT = 20

# ============================================================================
# END CONFIGURATION
# ============================================================================


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------

def _is_ignored(path: Path) -> bool:
    """Check if any path segment matches an ignored name (exact segment match)."""
    return any(part in IGNORE_NAMES for part in path.relative_to(REPO_ROOT).parts)


def tracked_files() -> list[str]:
    """Tracked paths from the git index.

    The map must be a function of committed state, so gitignored or
    local-only files (data snapshots, crawl runs, the photo cache) can
    never change it. Stage new files to include them; --write names any
    it saw and left out.
    """
    result = subprocess.run(
        ["git", "ls-files", "-z"],
        capture_output=True, text=True, cwd=REPO_ROOT, check=True,
    )
    return [rel for rel in result.stdout.split("\0") if rel]


def untracked_notables() -> list[str]:
    """Local files the map intentionally omits: untracked and not ignored."""
    result = subprocess.run(
        ["git", "ls-files", "--others", "--exclude-standard", "-z"],
        capture_output=True, text=True, cwd=REPO_ROOT, check=True,
    )
    return [rel for rel in result.stdout.split("\0") if rel and not _is_ignored(REPO_ROOT / rel)]


# ---------------------------------------------------------------------------
# Directory tree generation
# ---------------------------------------------------------------------------

def _collect_root_files() -> list[str]:
    """Collect notable files at the repo root for the tree."""
    notable_extensions = {
        ".md", ".txt", ".yml", ".yaml", ".json", ".toml", ".cfg", ".ini",
        ".swift", ".py", ".js", ".ts", ".go", ".rs", ".java", ".kt", ".rb",
        ".c", ".cpp", ".cs", ".php", ".ex", ".exs", ".dart",
    }
    notable_names = {
        "Makefile", "Dockerfile", "Gemfile", "Rakefile", "Procfile",
        "Vagrantfile", "Jenkinsfile", "LICENSE", "LICENCE",
    }
    files = []
    for rel in tracked_files():
        path = Path(rel)
        if len(path.parts) != 1:
            continue  # root level only
        if path.name in IGNORE_NAMES or path.name.startswith("."):
            continue
        if path.suffix in notable_extensions or path.name in notable_names:
            files.append(path.name)
    return sorted(files, key=str.lower)


def generate_tree() -> list[str]:
    """Generate a directory tree up to MAX_TREE_DEPTH levels, from the
    tracked file set. Directories that hold no tracked files never
    appear, so local-only data or cache directories cannot change the map.
    """
    dirs: set[str] = set()
    for rel in tracked_files():
        parent = posixpath.dirname(rel)
        while parent:
            dirs.add(parent)
            parent = posixpath.dirname(parent)

    def level(rel: str, line_prefix: str, depth: int) -> list[str]:
        if depth > MAX_TREE_DEPTH:
            return []
        prefix = rel + "/" if rel else ""
        children = sorted(
            {d[len(prefix):].split("/")[0] for d in dirs if d.startswith(prefix)},
            key=str.lower,
        )
        lines = []
        for i, name in enumerate(children):
            is_last = i == len(children) - 1
            connector = "└── " if is_last else "├── "
            annotation = TREE_ANNOTATIONS.get(name)
            suffix = f"  # {annotation}" if annotation else ""
            lines.append(f"{line_prefix}{connector}{name}/{suffix}")
            extension = "    " if is_last else "│   "
            lines.extend(level(prefix + name, line_prefix + extension, depth + 1))
        return lines

    return level("", "", 0)


# ---------------------------------------------------------------------------
# Entrypoints detection
# ---------------------------------------------------------------------------

def find_entrypoints() -> list[tuple[str, str]]:
    """Detect entry files by name, path pattern, and content markers."""
    entrypoints = []
    seen_paths: set[str] = set()

    SOURCE_EXTENSIONS = {
        ".swift", ".py", ".ts", ".tsx", ".js", ".jsx",
        ".go", ".rs", ".java", ".kt", ".rb", ".c", ".cpp", ".cc",
        ".cs", ".php", ".ex", ".exs", ".dart",
    }

    # Single pass over the repo for filename + content marker detection
    from fnmatch import fnmatch

    for path in REPO_ROOT.rglob("*"):
        if not path.is_file() or _is_ignored(path):
            continue
        rel = str(path.relative_to(REPO_ROOT))

        # 1a. Match by filename
        if path.name in ENTRYPOINT_NAMES and rel not in seen_paths:
            entrypoints.append((rel, f"Entry point ({path.name})"))
            seen_paths.add(rel)
            continue

        # 1b. Match by path pattern
        for pattern, description in ENTRYPOINT_PATH_PATTERNS.items():
            if fnmatch(rel, pattern) and rel not in seen_paths:
                entrypoints.append((rel, description))
                seen_paths.add(rel)
                break
        if rel in seen_paths:
            continue

        # 2. Match by content markers (source files only)
        if path.suffix not in SOURCE_EXTENSIONS:
            continue
        try:
            content = path.read_text(errors="ignore")[:8000]
            for marker, description in ENTRYPOINT_CONTENT_MARKERS.items():
                if marker in content:
                    entrypoints.append((rel, description))
                    seen_paths.add(rel)
                    break
        except (OSError, UnicodeDecodeError):
            pass

    # 3. Build config files
    build_files = [
        ("Makefile", "Build commands"),
        ("package.json", "Node.js package config"),
        ("Cargo.toml", "Rust package config"),
        ("go.mod", "Go module config"),
        ("pyproject.toml", "Python project config"),
        ("setup.py", "Python package config"),
        ("setup.cfg", "Python package config"),
        ("build.gradle", "Gradle build config"),
        ("build.gradle.kts", "Gradle build config (Kotlin)"),
        ("pom.xml", "Maven build config"),
        ("project.yml", "XcodeGen project definition"),
        ("Package.swift", "Swift Package Manager"),
        ("Gemfile", "Ruby dependencies"),
        ("docker-compose.yml", "Docker Compose"),
        ("docker-compose.yaml", "Docker Compose"),
        ("compose.yml", "Docker Compose"),
        ("compose.yaml", "Docker Compose"),
        ("Dockerfile", "Docker build"),
        ("CMakeLists.txt", "CMake build config"),
        ("BUILD", "Bazel build config"),
        ("WORKSPACE", "Bazel workspace"),
        ("Tiltfile", "Tilt dev environment"),
        ("Earthfile", "Earthly build config"),
    ]
    for name, desc in build_files:
        if (REPO_ROOT / name).exists() and name not in seen_paths:
            entrypoints.append((name, desc))

    # 4. CI files
    ci_patterns = [
        (".github/workflows", "GitHub Actions"),
        (".gitlab-ci.yml", "GitLab CI"),
        (".circleci/config.yml", "CircleCI"),
        ("Jenkinsfile", "Jenkins"),
        (".travis.yml", "Travis CI"),
        ("azure-pipelines.yml", "Azure Pipelines"),
        ("bitbucket-pipelines.yml", "Bitbucket Pipelines"),
        ("cloudbuild.yaml", "Google Cloud Build"),
        ("buildspec.yml", "AWS CodeBuild"),
    ]
    for pattern, desc in ci_patterns:
        ci_path = REPO_ROOT / pattern
        if ci_path.exists():
            if ci_path.is_dir():
                for f in ci_path.iterdir():
                    if f.suffix in {".yml", ".yaml"}:
                        entrypoints.append((str(f.relative_to(REPO_ROOT)), desc))
            else:
                entrypoints.append((pattern, desc))

    return sorted(set(entrypoints))


# ---------------------------------------------------------------------------
# File statistics
# ---------------------------------------------------------------------------

def file_stats() -> dict[str, int]:
    """Count tracked files by extension (includes extensionless files like
    Dockerfile). Ties are broken alphabetically so the ranking is stable
    across machines; filesystem traversal order must never leak into the map.
    """
    counts: Counter = Counter()
    for rel in tracked_files():
        path = Path(rel)
        if _is_ignored(REPO_ROOT / path):
            continue
        ext = path.suffix if path.suffix else f"(no ext: {path.name})"
        counts[ext] += 1
    ranked = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
    # Group extensionless files and keep top 15
    return dict(ranked[:15])


# ---------------------------------------------------------------------------
# Changelog generation
# ---------------------------------------------------------------------------

def parse_commit(line: str) -> tuple[str, str, str]:
    """Parse a git log line into (hash, category, message).

    Supports conventional commits including breaking change syntax (feat!:).
    """
    parts = line.split(" ", 1)
    if len(parts) < 2:
        return parts[0] if parts else "", "Other", ""

    commit_hash, message = parts
    msg_lower = message.lower()
    for prefix, category in CONVENTIONAL_COMMITS.items():
        if (msg_lower.startswith(prefix + ":")
                or msg_lower.startswith(prefix + "(")
                or msg_lower.startswith(prefix + "!:")
                or msg_lower.startswith(prefix + "!(")):
            return commit_hash, category, message
    return commit_hash, "Other", message


def generate_changelog() -> str:
    """Generate changelog from the most recent non-merge commits.

    Count-anchored and free of wall-clock data (no dates, no hashes).
    Not part of the --check drift gate: the listing is anchored to the
    ref's recent subjects, so the committed copy always trails the tip
    by the one commit that carries it.
    """
    try:
        result = subprocess.run(
            ["git", "log", "--oneline", f"-{CHANGELOG_COMMIT_COUNT}", "--no-merges"],
            capture_output=True, text=True, cwd=REPO_ROOT
        )
        lines = result.stdout.strip().split("\n") if result.stdout.strip() else []
    except (subprocess.SubprocessError, FileNotFoundError):
        lines = []

    categories: dict[str, list[tuple[str, str]]] = {}
    for line in lines:
        if not line.strip():
            continue
        commit_hash, category, message = parse_commit(line.strip())
        categories.setdefault(category, []).append((commit_hash, message))

    output = [
        "<!-- AUTO-GENERATED by scripts/atlas/generate_atlas.py -- do not edit manually -->",
        "# Changelog -- Recent Commits",
        "",
        "## Summary",
        "",
        f"{len(lines)} most recent commits (merges excluded).",
        "",
        "## Changes by Category",
        "",
    ]

    ordered_categories = list(CONVENTIONAL_COMMITS.values()) + ["Other"]
    for category in dict.fromkeys(ordered_categories):
        commits = categories.get(category, [])
        if not commits:
            continue
        output.append(f"### {category}")
        for commit_hash, message in commits:
            output.append(f"- {message}")
        output.append("")

    return "\n".join(output)


# ---------------------------------------------------------------------------
# Repo map generation
# ---------------------------------------------------------------------------

def generate_repo_map() -> str:
    """Generate the full repo-map.md content."""
    tree_lines = generate_tree()
    tree = "\n".join(tree_lines)

    # Root-level files
    root_files = _collect_root_files()
    root_files_section = ""
    if root_files:
        root_files_list = "\n".join(f"- `{f}`" for f in root_files)
        root_files_section = f"\n## Root Files\n\n{root_files_list}\n"

    entrypoints = find_entrypoints()
    entrypoints_table = "| File | Role |\n|------|------|\n"
    for path, desc in entrypoints:
        entrypoints_table += f"| `{path}` | {desc} |\n"

    stats = file_stats()
    stats_lines = "\n".join(f"| `{ext}` | {count} |" for ext, count in stats.items())
    stats_table = f"| Extension | Count |\n|-----------|-------|\n{stats_lines}\n"

    return f"""<!-- AUTO-GENERATED by scripts/atlas/generate_atlas.py -- do not edit manually -->
# Repo Map -- {REPO_NAME}

## Directory Tree

```
{REPO_NAME}/
{tree}
```
{root_files_section}
## Entrypoints

{entrypoints_table}

## File Statistics

{stats_table}

## Where to Look for X -- Router Table

| Task | Start Here |
|------|-----------|
| Search / query behavior (read path) | `src/es_query.py` (`find_edges` builds the request) answered by `src/local_index.py` from `ui/edges.json` — NOT `src/search.py`, which is the web-search provider chain |
| Rebuild the served corpus | `scripts/export_edges.py` turns `crawl/corpus.sqlite` (preferred) or `ui/graph.json` into `ui/edges.json`; every row must still pass `citation_reason` (locked by `tests/test_local_index.py`). `scripts/build_graph.py` rebuilds `ui/graph.json` from the store or `ui/edges.json` — `--check` reports staleness. The export deduplicates by move identity and refuses to shrink the served corpus without `--force` |
| Venue closure detection | `src/search.py` + `src/brightdata.py` (SERP parsing) + `ui/venue_sites.json`; workstream lives on branch `fix/closure-detection` |
| Add or change a facet (role/era/hood) | `src/roles.py` / `src/eras.py` / `src/hoods.py`, then `src/dossier.py` exposes them — both servers dispatch through it |
| Venue identity / aliasing | `src/venue_aliases.py` + `ui/venue_aliases.json` (human rulings override formatting folds) |
| Ingest new sources | `READING-LIST.md` (3-column table) then `python -m src.cli ingest` (`src/cli.py`, `src/pipeline.py`) — writes crawl/corpus.sqlite via `src/corpus_store.py`, never ES; `--urls-file` + `--sleep` for long runs (resumable: done URLs are skipped) |
| Tips triage (corrections inbox) | `scripts/review_tips.py` reads/marks `tips/` blobs in the venue-images Vercel Blob store; the function writes them via `src/tips_store.py`. Never auto-ingested |
| UI changes (explorer/landing/method) | `ui/*.html` per `DESIGN.md`; `vercel-app/build.sh` assembles the deploy dir from ui/ at build time |
| Venue photo discovery / attribution | `src/venue_images.py` + `scripts/backfill_images.py` (official sites only, license-clean); publish via `scripts/publish_venue_images.py` |
| Corpus backfill / re-stamping | `scripts/restamp_corpus.py` (facet vocab changes, store-based; replaces the two retired ES stampers), `scripts/stamp_score_sample.py`, `scripts/backfill_images.py` + re-export |
| Published-date extraction | `src/fetch.py` (`_PUB_PATTERNS`; `extract_published_at` returns the raw matched string, never a guess) |
| Run the test suite | `.venv/bin/python -m pytest tests/` from repo root (or `make test`) — hermetic, no live network |
| Deploy the Vercel twin | `vercel-app/build.sh`, then Vercel; handler is `vercel-app/api/search.py` (under `api/`, a thin adapter over `src/dossier.py`) |

## Danger Zones

| File/Area | Why It's Fragile |
|-----------|-----------------|
| `src/dossier.py` <-> the two adapters | One shared core: `ui/server.py` and `vercel-app/api/search.py` both dispatch to it; `tests/test_shared_core.py` fails if either adapter grows a copied dossier function |
| `vercel-app/api/` layout | The production handler is `vercel-app/api/search.py`; root-level `vercel-app/*.py` globs miss it |
| `src/local_index.py` request shapes | It implements only the Elasticsearch request shapes `src/dossier.py` / `src/es_query.py` send and raises `UnsupportedQuery` on anything else; a new query shape in dossier needs a matching case here, or the read path fails loudly |
| Facet `post_filter` over the retrieval window | Facets gate the ranked window after retrieval; a `size=0` window collects nothing for `post_filter` to gate — probes need a real, deep window |
| The dirty working tree | Untracked `ui/venue-images/*` photo cache (gitignored) plus possible uncommitted `crawl/venue_images.json` edits — deliberate, do not clean or revert |
| The citation gate | `citation_supported` + `evidence_in_article`; tips are NEVER auto-ingested — weakening the gate is the one product-integrity sin |
| `published_at` ES mapping | keyword, not date (inconsistent publisher formats would silently drop under a date type); mapping repairs restricted to a 4-field allowlist in `ensure_index` |
| `src/sources.py` | READING-LIST parser is coupled to the exact 3-column table shape |
| Gate-composition (facet/closure/resolution) | Restructured often; read `tests/test_review_3330654.py` before touching any gate |
| `tests/test_timeline.py` | Runs real JS extracted from `ui/explorer.html`; without bun/deno/node on PATH behavioral tests silently skip |
| RTK shell hook | Rewrites every shell command and prepends headers to stdout — piped values (esp. secrets) get silently corrupted; pipe via Python `subprocess.run(input=...)` |
"""


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(description="Generate atlas files for this repository")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--write", action="store_true", default=True, help="Write files (default)")
    group.add_argument("--check", action="store_true", help="Check if files are up to date")
    args = parser.parse_args()

    ATLAS_DIR.mkdir(parents=True, exist_ok=True)

    files = {
        ATLAS_DIR / "repo-map.md": generate_repo_map(),
        ATLAS_DIR / "08_CHANGELOG_RECENT.md": generate_changelog(),
    }
    # The changelog lists the most recent commit subjects, so the committed
    # copy is always one commit behind whatever ref --check runs against: a
    # commit cannot contain its own subject. It is refreshed by --write but
    # stays out of the drift gate; the repo map (a pure function of the tree)
    # remains gated.
    checked = {ATLAS_DIR / "repo-map.md": files[ATLAS_DIR / "repo-map.md"]}

    if args.check:
        stale = []
        for path, content in checked.items():
            if not path.exists():
                stale.append(f"MISSING: {path.relative_to(REPO_ROOT)}")
                continue
            existing = path.read_text()
            if existing != content:
                stale.append(f"STALE: {path.relative_to(REPO_ROOT)}")

        if stale:
            print("Atlas files are out of date:")
            for s in stale:
                print(f"  {s}")
            print("\nRun: python3 scripts/atlas/generate_atlas.py --write")
            sys.exit(1)
        else:
            print("Atlas files are up to date.")
            sys.exit(0)
    else:
        for path, content in files.items():
            path.write_text(content)
            print(f"  Wrote {path.relative_to(REPO_ROOT)}")
        skipped = untracked_notables()
        if skipped:
            print(f"  Note: {len(skipped)} local file(s) are untracked and left out of the map (stage or commit to include):")
            for rel in skipped[:10]:
                print(f"    {rel}")
            if len(skipped) > 10:
                print(f"    ... and {len(skipped) - 10} more")
        print("Atlas generation complete.")


if __name__ == "__main__":
    main()
