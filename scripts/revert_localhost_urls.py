#!/usr/bin/env python3
"""Point auth URLs back at localhost (strip private LAN IPs from .env)."""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ENV = ROOT / ".env"

# Replace any host that is a private IPv4 with localhost in these keys.
KEYS = {
    "BACKEND_CORS_ORIGINS",
    "FRONTEND_PUBLIC_URL",
    "GOOGLE_REDIRECT_URI",
    "NEXT_PUBLIC_API_URL",
    "NEXTAUTH_URL",
    "S3_PUBLIC_ENDPOINT_URL",
}

# Matches scheme://private-ip (port/path may follow).
PRIVATE_HOST = re.compile(
    r"(https?://)(?:"
    r"192\.168\.\d{1,3}\.\d{1,3}|"
    r"10\.\d{1,3}\.\d{1,3}\.\d{1,3}|"
    r"172\.(?:1[6-9]|2\d|3[0-1])\.\d{1,3}\.\d{1,3}"
    r")"
)


def fix_value(key: str, value: str) -> str:
    fixed = PRIVATE_HOST.sub(r"\1localhost", value)
    if key == "BACKEND_CORS_ORIGINS":
        # Drop duplicate localhost entries after rewrite.
        parts = []
        seen: set[str] = set()
        for part in fixed.split(","):
            p = part.strip().rstrip("/")
            if not p or p in seen:
                continue
            seen.add(p)
            parts.append(p)
        if "http://localhost:3010" not in seen:
            parts.insert(0, "http://localhost:3010")
        fixed = ",".join(parts)
    return fixed


def main() -> int:
    if not ENV.is_file():
        print(f"missing {ENV}", file=sys.stderr)
        return 1
    lines = ENV.read_text().splitlines(keepends=True)
    out: list[str] = []
    changed = 0
    for line in lines:
        raw = line.rstrip("\n")
        if not raw or raw.lstrip().startswith("#") or "=" not in raw:
            out.append(line)
            continue
        key, _, val = raw.partition("=")
        key = key.strip()
        if key not in KEYS:
            out.append(line)
            continue
        new_val = fix_value(key, val)
        if new_val != val:
            changed += 1
            nl = "\n" if line.endswith("\n") else ""
            out.append(f"{key}={new_val}{nl}")
            print(f"updated {key}")
            print(f"  was: {val}")
            print(f"  now: {new_val}")
        else:
            out.append(line)
    if changed:
        ENV.write_text("".join(out))
        print(f"wrote {changed} change(s) to {ENV}")
    else:
        print("no LAN IP URLs found — .env already localhost")
    print("Restart: docker compose up -d --force-recreate backend frontend")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
