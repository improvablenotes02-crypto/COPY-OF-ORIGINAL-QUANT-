#!/usr/bin/env python3
"""Read-only export of finalized Delta India L2 evidence to private Vercel Blob."""
from __future__ import annotations

import hashlib
import json
import os
import traceback
from pathlib import Path

from vercel.blob import sync as blob

ROOTS = {
    "BTCUSD": Path("/data/delta_india_btcusd_24h"),
    "ETHUSD": Path("/data/delta_india_ethusd_24h"),
}
DESTINATION_PREFIX = "delta-india/2026-11-30"


def upload_bytes(pathname: str, body: bytes) -> None:
    blob.put_blob(
        pathname,
        body,
        access="private",
        content_length=len(body),
        allow_overwrite=True,
    )


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(4 * 1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def one_match(root: Path, pattern: str) -> Path:
    matches = sorted(root.glob(pattern))
    if len(matches) != 1:
        raise RuntimeError(f"{root}: expected exactly one {pattern}, found {len(matches)}")
    path = matches[0]
    if not path.is_file() or path.is_symlink():
        raise RuntimeError(f"Refusing non-regular evidence file: {path}")
    return path


def export_file(symbol: str, path: Path) -> None:
    before = path.stat()
    digest = sha256_file(path)
    pathname = f"{DESTINATION_PREFIX}/{symbol}/{path.name}"
    with path.open("rb") as source:
        opened = os.fstat(source.fileno())
        if (opened.st_size, opened.st_mtime_ns, opened.st_ino) != (
            before.st_size, before.st_mtime_ns, before.st_ino
        ):
            raise RuntimeError(f"Evidence changed before upload: {path}")
        uploaded = blob.put_blob(
            pathname,
            source,
            access="private",
            content_length=before.st_size,
            allow_overwrite=True,
        )
        after = os.fstat(source.fileno())
    current = path.stat()
    if (after.st_size, after.st_mtime_ns, after.st_ino) != (
        before.st_size, before.st_mtime_ns, before.st_ino
    ) or (current.st_size, current.st_mtime_ns, current.st_ino) != (
        before.st_size, before.st_mtime_ns, before.st_ino
    ):
        raise RuntimeError(f"Evidence changed during upload: {path}")
    print(json.dumps({
        "symbol": symbol,
        "local_path": str(path),
        "blob_pathname": uploaded.pathname,
        "blob_url": uploaded.url,
        "etag": uploaded.etag,
        "bytes": before.st_size,
        "sha256": digest,
        "access": "private",
    }, sort_keys=True), flush=True)


def main() -> None:
    if not os.environ.get("BLOB_READ_WRITE_TOKEN"):
        raise RuntimeError("BLOB_READ_WRITE_TOKEN is not set")
    present = [(symbol, root) for symbol, root in ROOTS.items() if root.exists()]
    data_entries = []
    data_root = Path("/data")
    if data_root.exists() and data_root.is_dir():
        for item in sorted(data_root.iterdir()):
            try:
                st = item.lstat()
                data_entries.append({
                    "name": item.name,
                    "is_dir": item.is_dir(),
                    "is_symlink": item.is_symlink(),
                    "size": st.st_size,
                })
            except OSError as exc:
                data_entries.append({"name": item.name, "error": str(exc)})
    if len(present) != 1:
        report = {"present_roots": [symbol for symbol, _ in present], "data_entries": data_entries}
        upload_bytes("delta-india/diagnostics/unknown-worker.json", json.dumps(report, sort_keys=True).encode())
        raise RuntimeError(f"Expected exactly one symbol directory on this worker; found {len(present)}")
    symbol, root = present[0]
    report_path = f"delta-india/diagnostics/{symbol}.json"
    report = {"symbol": symbol, "root": str(root), "data_entries": data_entries}
    try:
        if root.is_symlink() or not root.is_dir():
            raise RuntimeError(f"Refusing unexpected capture directory: {root}")
        report["root_entries"] = [
            {"name": p.name, "is_file": p.is_file(), "is_symlink": p.is_symlink(),
             "size": p.stat().st_size if p.is_file() and not p.is_symlink() else None}
            for p in sorted(root.iterdir())
        ]
        raw = one_match(root, "raw_l2_capture_*.jsonl")
        summary = one_match(root, "l2_quality_summary_*.json")
        with summary.open("r", encoding="utf-8") as source:
            json.load(source)
        upload_bytes(report_path, json.dumps(report, sort_keys=True).encode())
        export_file(symbol, raw)
        export_file(symbol, summary)
        report["export_status"] = "complete"
        upload_bytes(report_path, json.dumps(report, sort_keys=True).encode())
    except Exception as exc:
        report["export_status"] = "error"
        report["error"] = repr(exc)
        report["traceback"] = traceback.format_exc()
        upload_bytes(report_path, json.dumps(report, sort_keys=True).encode())
        raise


if __name__ == "__main__":
    main()
