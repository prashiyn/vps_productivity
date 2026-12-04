#!/usr/bin/env bash
# Shallow scan only — lost+found can hang on deep find/du.
# Run: sudo bash scripts/check_lostfound_docker_volumes.sh
set -euo pipefail

LOST="${1:-/media/prashanth/extmnt1/lost+found}"
DOCKER_ROOT="${2:-/media/prashanth/extmnt1/docker-root}"

if [[ "$(id -u)" -ne 0 ]]; then
  echo "Need root. Re-run with sudo." >&2
  exit 1
fi

echo "=== lost+found top (newest first, first 60) ==="
ls -lt "$LOST" | head -60
echo
echo "=== top-level dirs modified Nov 26 / Nov 30 (name + mtime only) ==="
find "$LOST" -maxdepth 1 -type d -newermt '2026-11-26' ! -newermt '2026-12-01' -printf '%TY-%Tm-%Td %TH:%TM  %f\n' | sort
echo
echo "=== quick PG_VERSION check (maxdepth 4, stop after 20 hits) ==="
find "$LOST" -maxdepth 4 -name PG_VERSION 2>/dev/null | head -20
echo
echo "=== quick docker volume-ish _data/PG_VERSION (maxdepth 5) ==="
find "$LOST" -maxdepth 5 -path '*/_data/PG_VERSION' 2>/dev/null | head -20
echo
echo "=== peek known large/recent candidates (no recursive du) ==="
for id in 15073284 15073287 15073292 15073320 15096588; do
  d="$LOST/#$id"
  [[ -e "$d" ]] || continue
  echo "---- #$id ----"
  ls -la "$d" | head -25
  [[ -f "$d/PG_VERSION" ]] && echo "PG_VERSION=$(cat "$d/PG_VERSION")"
  [[ -f "$d/_data/PG_VERSION" ]] && echo "_data/PG_VERSION=$(cat "$d/_data/PG_VERSION")"
  # one level only
  find "$d" -maxdepth 2 -name PG_VERSION 2>/dev/null | head -5
  echo
done

echo "=== docker-root/volumes name matches ==="
if [[ -d "$DOCKER_ROOT/volumes" ]]; then
  ls -lt "$DOCKER_ROOT/volumes" | grep -iE 'vps|postgres|productivity|minio|wct' | head -40 || echo "(no name match)"
else
  echo "missing $DOCKER_ROOT/volumes"
fi

echo
echo "Done (shallow)."
