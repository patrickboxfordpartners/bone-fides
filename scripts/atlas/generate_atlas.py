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
import subprocess
import sys
from collections import Counter
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
ATLAS_DIR = REPO_ROOT / "docs" / "atlas"
REPO_NAME = REPO_ROOT.name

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
    try:
        for entry in sorted(REPO_ROOT.iterdir(), key=lambda p: p.name.lower()):
            if not entry.is_file() or entry.name in IGNORE_NAMES:
                continue
            if entry.name.startswith("."):
                continue
            if entry.suffix in notable_extensions or entry.name in notable_names:
                files.append(entry.name)
    except PermissionError:
        pass
    return files


def generate_tree(root: Path, prefix: str = "", depth: int = 0) -> list[str]:
    """Generate a directory tree up to MAX_TREE_DEPTH levels."""
    if depth > MAX_TREE_DEPTH:
        return []

    lines = []
    try:
        entries = sorted(root.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))
    except PermissionError:
        return []

    dirs = [e for e in entries if e.is_dir() and e.name not in IGNORE_NAMES]

    for i, entry in enumerate(dirs):
        is_last = i == len(dirs) - 1
        connector = "└── " if is_last else "├── "
        annotation = TREE_ANNOTATIONS.get(entry.name)
        suffix = f"  # {annotation}" if annotation else ""
        lines.append(f"{prefix}{connector}{entry.name}/{suffix}")
        extension = "    " if is_last else "│   "
        lines.extend(generate_tree(entry, prefix + extension, depth + 1))

    return lines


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
    """Count files by extension (includes extensionless files like Dockerfile)."""
    counts: Counter = Counter()
    for path in REPO_ROOT.rglob("*"):
        if not path.is_file() or _is_ignored(path):
            continue
        ext = path.suffix if path.suffix else f"(no ext: {path.name})"
        counts[ext] += 1
    # Group extensionless files and keep top 15
    return dict(counts.most_common(15))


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
    tree_lines = generate_tree(REPO_ROOT)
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
| Hybrid search / ES query behavior | `src/es.py` (`find_edges`) — NOT `src/search.py`, which is the web-search provider chain |
| Venue closure detection | `src/search.py` + `src/brightdata.py` (SERP parsing) + `ui/venue_sites.json`; workstream lives on branch `fix/closure-detection` |
| Add or change a facet (role/era/hood) | `src/roles.py` / `src/eras.py` / `src/hoods.py`, then BOTH twins: `ui/server.py` + `vercel-app/api/search.py` |
| Venue identity / aliasing | `src/venue_aliases.py` + `ui/venue_aliases.json` (human rulings override formatting folds) |
| Ingest new sources | `READING-LIST.md` (3-column table) then `python -m src.cli ingest` (`src/cli.py`, `src/pipeline.py`) |
| Tips triage (corrections inbox) | `src/review_tips.py`; tips live in ES index `bone-fides-tips`, never auto-ingested |
| UI changes (explorer/landing/method) | `ui/*.html` per `DESIGN.md`; twin sync via `vercel-app/build.sh` + `tests/test_twin_parity.py` |
| Venue photo discovery / attribution | `src/venue_images.py` + `src/backfill_images.py` (official sites only, license-clean) |
| Corpus backfill / re-stamping | `src/stamp_role_buckets.py`, `src/stamp_era_hoods.py`, `src/stamp_score_sample.py` |
| Published-date extraction | `src/fetch.py` (`_PUB_PATTERNS`; `extract_published_at` returns the raw matched string, never a guess) |
| Run the test suite | `.venv/bin/python -m pytest tests/` from repo root (or `make test`) — hermetic, no live network |
| Deploy the Vercel twin | `vercel-app/build.sh`, then Vercel; handler is `vercel-app/api/search.py` (under `api/`) |

## Danger Zones

| File/Area | Why It's Fragile |
|-----------|-----------------|
| `ui/server.py` <-> `vercel-app/api/search.py` | Twin servers: a change that lands in only one ships a bug to exactly one runtime; `tests/test_twin_parity.py` AST-compares all shared functions |
| `vercel-app/api/` layout | The production handler is `vercel-app/api/search.py`; root-level `vercel-app/*.py` globs miss it |
| Facet `post_filter` over the RRF window | This ES version rejects `sparse_vector` inside bool; a `size=0` window collects nothing for `post_filter` to gate — probes need a real, deep window |
| The dirty working tree | ~110 modified tracked files, ~370 untracked `ui/venue-images/*`, modified `data_venue_images.json` — deliberate, do not clean or revert |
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
        print("Atlas generation complete.")


if __name__ == "__main__":
    main()
