#!/usr/bin/env python3
"""Download a Workspace user's Google Drive to a local folder.

Uses the same domain-wide-delegation service account as WCT
(`GMAIL_CREDENTIALS_PATH` / `GOOGLE_APPLICATION_CREDENTIALS` from `.env`).

Requires Admin Console domain-wide delegation for this extra scope (in addition
to gmail.readonly):

  https://www.googleapis.com/auth/drive.readonly

Also enable the Google Drive API on the GCP project.

Usage (uv — from repo root):
  uv run --project backend python scripts/download_google_drive.py user@vpstechnics.in
  uv run --project backend python scripts/download_google_drive.py user@vpstechnics.in --out ./drive_exports
  uv run --project backend python scripts/download_google_drive.py user@vpstechnics.in --include-shared
  uv run --project backend python scripts/download_google_drive.py user@vpstechnics.in --dry-run

Or from backend/:
  uv run python ../scripts/download_google_drive.py user@vpstechnics.in --dry-run

Or via Docker:
  docker compose exec backend python /app/scripts/download_google_drive.py user@example.com
"""

from __future__ import annotations

import argparse
import io
import os
import re
import sys
import time
from pathlib import Path
from typing import Any

# Repo layout: scripts/ → parent is repo root; backend app lives under backend/
REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_ROOT = REPO_ROOT / "backend"
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

DRIVE_READONLY_SCOPE = "https://www.googleapis.com/auth/drive.readonly"

# Native Google types → (export MIME, file extension)
GOOGLE_EXPORTS: dict[str, tuple[str, str]] = {
    "application/vnd.google-apps.document": (
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        ".docx",
    ),
    "application/vnd.google-apps.spreadsheet": (
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        ".xlsx",
    ),
    "application/vnd.google-apps.presentation": (
        "application/vnd.openxmlformats-officedocument.presentationml.presentation",
        ".pptx",
    ),
    "application/vnd.google-apps.drawing": ("application/pdf", ".pdf"),
    "application/vnd.google-apps.jam": ("application/pdf", ".pdf"),
}

SKIP_MIME_PREFIXES = (
    "application/vnd.google-apps.form",
    "application/vnd.google-apps.map",
    "application/vnd.google-apps.site",
    "application/vnd.google-apps.folder",
    "application/vnd.google-apps.shortcut",
)

FOLDER_MIME = "application/vnd.google-apps.folder"
SHORTCUT_MIME = "application/vnd.google-apps.shortcut"


def _load_dotenv(path: Path) -> None:
    """Minimal .env loader (no dependency). Does not override existing env."""
    if not path.is_file():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, val = line.partition("=")
        key = key.strip()
        val = val.strip().strip("'").strip('"')
        if key and key not in os.environ:
            os.environ[key] = val


def _resolve_credentials_path() -> Path:
    raw = (
        os.environ.get("GMAIL_CREDENTIALS_PATH")
        or os.environ.get("GOOGLE_APPLICATION_CREDENTIALS")
        or "config/credentials.json"
    )
    path = Path(raw)
    candidates = [
        path,
        REPO_ROOT / raw,
        REPO_ROOT / "config" / Path(raw).name,
        Path.cwd() / raw,
        Path("/app") / raw,
        Path("/app/config") / Path(raw).name,
    ]
    for c in candidates:
        if c.is_file():
            return c.resolve()
    raise FileNotFoundError(
        f"Service-account credentials not found (tried {raw!r}). "
        "Set GMAIL_CREDENTIALS_PATH in .env to config/credentials.json."
    )


def _safe_name(name: str, fallback: str = "untitled") -> str:
    name = (name or fallback).strip() or fallback
    # Strip path separators and control chars
    name = re.sub(r"[/\\:\0<>\"|?*]", "_", name)
    name = re.sub(r"\s+", " ", name).strip(" .")
    return name[:180] or fallback


def _unique_path(path: Path) -> Path:
    if not path.exists():
        return path
    stem, suffix = path.stem, path.suffix
    for i in range(2, 10_000):
        candidate = path.with_name(f"{stem} ({i}){suffix}")
        if not candidate.exists():
            return candidate
    raise RuntimeError(f"Cannot find unique name for {path}")


def build_drive_service(credentials_path: Path, mailbox: str):
    from google.oauth2 import service_account
    from googleapiclient.discovery import build

    creds = service_account.Credentials.from_service_account_file(
        str(credentials_path),
        scopes=[DRIVE_READONLY_SCOPE],
    )
    delegated = creds.with_subject(mailbox)
    return build("drive", "v3", credentials=delegated, cache_discovery=False)


def list_all_files(service, *, include_shared: bool) -> list[dict[str, Any]]:
    """List files visible to the user (My Drive, or My Drive + shared with me)."""
    q_parts = ["trashed = false"]
    if not include_shared:
        q_parts.append("'me' in owners")
    query = " and ".join(q_parts)

    fields = (
        "nextPageToken, files(id, name, mimeType, parents, size, "
        "shortcutDetails, driveId, owners)"
    )
    files: list[dict[str, Any]] = []
    page_token: str | None = None
    while True:
        resp = (
            service.files()
            .list(
                q=query,
                spaces="drive",
                fields=fields,
                pageSize=1000,
                pageToken=page_token,
                supportsAllDrives=True,
                includeItemsFromAllDrives=include_shared,
                corpora="user",
            )
            .execute()
        )
        batch = resp.get("files") or []
        files.extend(batch)
        page_token = resp.get("nextPageToken")
        if not page_token:
            break
        print(f"  listed {len(files)} items…", flush=True)
    return files


def build_folder_paths(files: list[dict[str, Any]]) -> dict[str, Path]:
    """Map folder id → relative Path under the export root."""
    by_id = {f["id"]: f for f in files}
    folders = {
        f["id"]: f for f in files if f.get("mimeType") == FOLDER_MIME
    }
    cache: dict[str, Path] = {}

    def path_for(folder_id: str, stack: set[str] | None = None) -> Path:
        if folder_id in cache:
            return cache[folder_id]
        stack = stack or set()
        if folder_id in stack:
            return Path("_cycle")
        stack.add(folder_id)
        folder = folders.get(folder_id)
        if not folder:
            # Parent not in listing (shared root / missing) — park under _shared_roots
            return Path("_shared_roots") / folder_id[:8]
        name = _safe_name(folder.get("name") or "folder")
        parents = folder.get("parents") or []
        if not parents:
            rel = Path(name)
        else:
            rel = path_for(parents[0], stack) / name
        cache[folder_id] = rel
        return rel

    for fid in folders:
        path_for(fid)
    return cache


def parent_dir_for(
    file_meta: dict[str, Any], folder_paths: dict[str, Path]
) -> Path:
    parents = file_meta.get("parents") or []
    if not parents:
        return Path("_root")
    pid = parents[0]
    if pid in folder_paths:
        return folder_paths[pid]
    return Path("_shared_roots") / pid[:8]


def download_binary(service, file_id: str) -> bytes:
    from googleapiclient.http import MediaIoBaseDownload

    request = service.files().get_media(fileId=file_id, supportsAllDrives=True)
    buf = io.BytesIO()
    downloader = MediaIoBaseDownload(buf, request, chunksize=1024 * 1024)
    done = False
    while not done:
        _, done = downloader.next_chunk()
    return buf.getvalue()


def export_google_doc(service, file_id: str, export_mime: str) -> bytes:
    from googleapiclient.http import MediaIoBaseDownload

    request = service.files().export_media(fileId=file_id, mimeType=export_mime)
    buf = io.BytesIO()
    downloader = MediaIoBaseDownload(buf, request, chunksize=1024 * 1024)
    done = False
    while not done:
        _, done = downloader.next_chunk()
    return buf.getvalue()


def save_file(
    service,
    meta: dict[str, Any],
    dest_dir: Path,
    *,
    dry_run: bool,
) -> str:
    mime = meta.get("mimeType") or "application/octet-stream"
    name = _safe_name(meta.get("name") or meta["id"])
    file_id = meta["id"]

    if mime == FOLDER_MIME:
        return "folder"
    if mime == SHORTCUT_MIME:
        return "shortcut-skipped"
    if any(mime.startswith(p) for p in SKIP_MIME_PREFIXES):
        return f"skipped:{mime}"

    if mime in GOOGLE_EXPORTS:
        export_mime, ext = GOOGLE_EXPORTS[mime]
        if not name.lower().endswith(ext):
            name = f"{name}{ext}"
        out = _unique_path(dest_dir / name)
        if dry_run:
            return f"would-export:{out.name}"
        data = export_google_doc(service, file_id, export_mime)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(data)
        return f"exported:{out.name} ({len(data)} bytes)"

    # Binary / uploaded file
    out = _unique_path(dest_dir / name)
    if dry_run:
        return f"would-download:{out.name}"
    data = download_binary(service, file_id)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(data)
    return f"downloaded:{out.name} ({len(data)} bytes)"


def run(
    mailbox: str,
    out_root: Path,
    *,
    include_shared: bool,
    dry_run: bool,
    credentials_path: Path | None = None,
) -> int:
    _load_dotenv(REPO_ROOT / ".env")
    creds_path = credentials_path or _resolve_credentials_path()
    print(f"Credentials: {creds_path}")
    print(f"Impersonating: {mailbox}")
    print(f"Output: {out_root.resolve()}")
    print(f"Include shared-with-me: {include_shared}")
    if dry_run:
        print("DRY RUN — no files will be written")

    try:
        service = build_drive_service(creds_path, mailbox)
    except Exception as exc:
        print(f"Failed to build Drive client: {exc}", file=sys.stderr)
        print(
            "\nIf this is a scope error, add domain-wide delegation for:\n"
            f"  {DRIVE_READONLY_SCOPE}\n"
            "and enable the Google Drive API on the GCP project.",
            file=sys.stderr,
        )
        return 1

    # Smoke-test auth early
    try:
        about = service.about().get(fields="user").execute()
        print(f"Drive user: {about.get('user', {}).get('emailAddress')}")
    except Exception as exc:
        print(f"Drive API auth failed: {exc}", file=sys.stderr)
        print(
            "\nMost common fix: Workspace Admin → Security → Domain-wide delegation\n"
            f"authorize the service-account client_id with scope:\n  {DRIVE_READONLY_SCOPE}",
            file=sys.stderr,
        )
        return 1

    print("Listing files…")
    files = list_all_files(service, include_shared=include_shared)
    print(f"Found {len(files)} items")

    folder_paths = build_folder_paths(files)
    target_root = out_root / _safe_name(mailbox.replace("@", "_at_"))
    if not dry_run:
        target_root.mkdir(parents=True, exist_ok=True)

    # Create folder tree first
    for fid, rel in folder_paths.items():
        folder_abs = target_root / rel
        if dry_run:
            continue
        folder_abs.mkdir(parents=True, exist_ok=True)

    ok = 0
    skipped = 0
    errors = 0
    for i, meta in enumerate(files, start=1):
        mime = meta.get("mimeType") or ""
        if mime == FOLDER_MIME:
            skipped += 1
            continue
        rel_parent = parent_dir_for(meta, folder_paths)
        dest_dir = target_root / rel_parent
        label = meta.get("name") or meta["id"]
        try:
            # Light throttle to stay under Drive quotas
            if i % 20 == 0:
                time.sleep(0.5)
            result = save_file(service, meta, dest_dir, dry_run=dry_run)
            if result.startswith("skipped") or result.startswith("shortcut"):
                skipped += 1
                print(f"[{i}/{len(files)}] skip  {label}: {result}")
            else:
                ok += 1
                print(f"[{i}/{len(files)}] ok    {label}: {result}")
        except Exception as exc:
            errors += 1
            print(f"[{i}/{len(files)}] FAIL  {label}: {exc}", file=sys.stderr)
            # Back off briefly on quota / transient errors
            time.sleep(1.0)

    print(
        f"\nDone. ok={ok} skipped={skipped} errors={errors} "
        f"→ {target_root.resolve()}"
    )
    return 0 if errors == 0 else 2


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Download a Workspace user's Google Drive via domain-wide delegation."
    )
    parser.add_argument(
        "mailbox",
        help="Workspace email to impersonate (e.g. user@vpstechnics.in)",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=REPO_ROOT / "drive_exports",
        help="Local output directory (default: ./drive_exports)",
    )
    parser.add_argument(
        "--include-shared",
        action="store_true",
        help="Also download files shared with the user (not only owned by them)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="List what would be downloaded without writing files",
    )
    parser.add_argument(
        "--credentials",
        type=Path,
        default=None,
        help="Override path to service-account JSON (default: from .env)",
    )
    args = parser.parse_args(argv)
    mailbox = args.mailbox.strip().lower()
    if "@" not in mailbox:
        print("mailbox must be a full email address", file=sys.stderr)
        return 1
    return run(
        mailbox,
        args.out,
        include_shared=args.include_shared,
        dry_run=args.dry_run,
        credentials_path=args.credentials,
    )


if __name__ == "__main__":
    raise SystemExit(main())
