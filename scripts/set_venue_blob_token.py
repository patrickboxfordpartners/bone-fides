#!/usr/bin/env python3
"""Set VENUE_IMAGES_READ_WRITE_TOKEN in .env from the macOS clipboard.

Dashboard flow: Vercel -> Storage -> bone-fides-venue-images -> Read-Write
Token -> copy. Then run this script: it takes the token straight from the
clipboard, validates it against the Blob API (a read-only list call, nothing
is written to the store), and upserts it into .env. The value never appears
in the terminal or a transcript.

Usage:  ./scripts/set_venue_blob_token.py   (macOS only; uses pbpaste)
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENV_PATH = os.path.join(ROOT, ".env")
KEY = "VENUE_IMAGES_READ_WRITE_TOKEN"


def clipboard() -> str:
    return subprocess.run(
        ["pbpaste"], capture_output=True, text=True, check=True
    ).stdout.strip()


def token_is_live(token: str) -> tuple[bool, str]:
    """Validate via a read-only list call; a good token returns 200."""
    req = urllib.request.Request(
        "https://blob.vercel-storage.com?list=1",
        headers={"Authorization": f"Bearer {token}"},
        method="GET",
    )
    try:
        with urllib.request.urlopen(req) as res:
            res.read()
            return True, ""
    except urllib.error.HTTPError as e:
        return False, f"HTTP {e.code}: {e.read().decode(errors='replace')[:200]}"
    except urllib.error.URLError as e:
        return False, f"could not reach blob.vercel-storage.com: {e.reason}"


def upsert_env(token: str) -> None:
    lines: list[str] = []
    if os.path.exists(ENV_PATH):
        for line in open(ENV_PATH).read().splitlines():
            # Match the key after stripping, so " KEY = value" is replaced,
            # not appended beside (a leftover would win under load_env's
            # first-match-wins and silently keep the old token in play).
            if "=" in line and line.partition("=")[0].strip() == KEY:
                continue
            lines.append(line)
    lines.append(f"{KEY}={token}")
    with open(ENV_PATH, "w") as f:
        f.write("\n".join(lines) + "\n")
    os.chmod(ENV_PATH, 0o600)


def main() -> int:
    token = clipboard()
    if not token or "\n" in token or " " in token:
        print("Clipboard does not hold a bare token (empty, multi-line, or spaced).")
        print("Copy the store's Read-Write Token in the dashboard, then re-run.")
        return 1
    ok, err = token_is_live(token)
    if not ok:
        print(f"Blob API rejected this token ({err}). Nothing written.")
        print("Check that you copied the bone-fides-venue-images Read-Write Token.")
        return 1
    upsert_env(token)
    print(f"Token validated against the Blob API and written to .env ({len(token)} chars).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
