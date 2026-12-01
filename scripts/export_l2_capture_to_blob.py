#!/usr/bin/env python3
"""Read-only export of finalized Delta India L2 evidence to private Vercel Blob."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

from vercel.blob import sync as blob

ROOTS = {
    "BTCUSD": Path("/data/delta_india_btcusd_24h"),
    "ETHUSD": Path("/data/delta_india_ethusd_24h"),
}
DESTINATION_PREFIX = "delta-india/2026-11-30"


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
    exported = 0
    for symbol, root in ROOTS.items():
        # Each Railway worker has its own symbol-specific volume; skip the other symbol.
        if not root.exists():
            continue
        if root.is_symlink() or not root.is_dir():
            raise RuntimeError(f"Refusing unexpected capture directory: {root}")
        raw = one_match(root, "raw_l2_capture_*.jsonl")
        summary = one_match(root, "l2_quality_summary_*.json")
        with summary.open("r", encoding="utf-8") as source:
            json.load(source)
        export_file(symbol, raw)
        export_file(symbol, summary)
        exported += 1
    if exported != 1:
        raise RuntimeError(f"Expected exactly one symbol directory on this worker; exported {exported}")


if __name__ == "__main__":
    main()
