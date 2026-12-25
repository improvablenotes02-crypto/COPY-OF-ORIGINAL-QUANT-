"""Build, verify and emit a detached record for the exact CI release candidate.

This script intentionally builds twice outside the source tree, compares the
archive bytes, validates ZIP integrity and secret exclusions, then copies the
verified first archive to the requested destination. It does not publish a
GitHub Release or enable trading.
"""
from __future__ import annotations

import argparse
import hashlib
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import unicodedata
import zipfile
from pathlib import Path

SECRET_EXACT = {".env", ".env.local", ".env.test", ".env.prod", "credentials"}
SECRET_SUFFIXES = {".pem", ".key", ".secret", ".secrets", ".p12", ".pfx", ".keystore"}
_HEX64 = re.compile(r"[0-9a-f]{64}\Z")


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def publish_bytes_no_clobber(path: Path, payload: bytes) -> None:
    """Atomically publish complete bytes without replacing an existing path."""
    path.parent.mkdir(parents=True, exist_ok=True)
    staged_fd, staged_name = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".staged", dir=path.parent
    )
    staged = Path(staged_name)
    try:
        with os.fdopen(staged_fd, "wb") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.link(staged, path)
    finally:
        staged.unlink(missing_ok=True)


def prohibited_member(name: str) -> bool:
    path = Path(name)
    base = path.name.lower()
    if base.startswith(".env") and base != ".env.example":
        return True
    if base in SECRET_EXACT or path.suffix.lower() in SECRET_SUFFIXES:
        return True
    if "credentials" in base and path.suffix.lower() in {".json", ".txt"}:
        return True
    return False


def verify_archive(path: Path) -> tuple[int, list[str]]:
    with zipfile.ZipFile(path) as archive:
        members = archive.namelist()
        if len(members) != len(set(members)):
            raise RuntimeError("archive contains duplicate member names")
        for info in archive.infolist():
            if info.flag_bits & 0x1:
                raise RuntimeError(f"encrypted ZIP member is not permitted: {info.filename}")
            mode = (info.external_attr >> 16) & 0xFFFF
            file_type = stat.S_IFMT(mode)
            if info.is_dir() or info.filename.endswith("/"):
                raise RuntimeError(f"directory ZIP entries are not permitted: {info.filename}")
            if file_type not in (0, stat.S_IFREG):
                raise RuntimeError(f"non-regular ZIP member is not permitted: {info.filename}")
        damaged = archive.testzip()
        if damaged:
            raise RuntimeError("ZIP CRC failure: " + damaged)
        bad = [name for name in members if prohibited_member(name)]
        if bad:
            raise RuntimeError("prohibited secret-like members: " + ", ".join(bad))
        if "BUILD_MANIFEST.sha256" not in members:
            raise RuntimeError("archive is missing BUILD_MANIFEST.sha256")
        try:
            manifest = archive.read("BUILD_MANIFEST.sha256").decode("utf-8")
        except UnicodeDecodeError as exc:
            raise RuntimeError("manifest is not valid UTF-8") from exc
        manifest_hashes: dict[str, str] = {}
        portable_names: dict[str, str] = {}
        for line_number, line in enumerate(manifest.splitlines(), 1):
            if not line.strip():
                continue
            parts = line.split(None, 1)
            if len(parts) != 2 or not _HEX64.fullmatch(parts[0]):
                raise RuntimeError(f"malformed manifest line {line_number}")
            digest, name = parts
            name = name.strip()
            # ZIP member names are POSIX paths regardless of host platform.
            # Treat archive paths as portable POSIX paths, but also reject
            # Windows drive-qualified paths and control characters. A ZIP
            # created on Linux may still be extracted on Windows.
            drive_qualified = bool(re.match(r"^[A-Za-z]:", name))
            has_control = any(ord(char) < 32 or ord(char) == 127 for char in name)
            parts = name.split("/")
            # Windows extraction adds hazards beyond traversal: NTFS alternate
            # data streams, reserved DOS device basenames, invalid filename
            # characters, and names normalized by trimming dots or spaces.
            reserved_devices = {"CON", "PRN", "AUX", "NUL"}
            reserved_devices.update(f"COM{i}" for i in range(1, 10))
            reserved_devices.update(f"LPT{i}" for i in range(1, 10))
            windows_invalid = any(
                any(char in '<>:\"|?*' for char in part)
                or part.endswith((".", " "))
                or part.split(".", 1)[0].upper() in reserved_devices
                # Win32 also reserves the superscript 1/2/3 spellings.
                or part.split(".", 1)[0].upper() in {
                    "COM¹", "COM²", "COM³", "LPT¹", "LPT²", "LPT³"
                }
                # Keep each component within the common Win32/NTFS limit.
                or len(part.encode("utf-16-le")) // 2 > 255
                for part in parts
            )
            if (not name or name.startswith("/") or drive_qualified
                    or has_control or "\\" in name or windows_invalid
                    or any(part in {"", ".", ".."} for part in parts)):
                raise RuntimeError(f"unsafe manifest path on line {line_number}: {name!r}")
            if name == "BUILD_MANIFEST.sha256":
                raise RuntimeError("manifest must not contain its own hash")
            if name in manifest_hashes:
                raise RuntimeError(f"duplicate manifest path: {name}")
            # Normalize canonically equivalent Unicode names before case folding.
            # This prevents NFC/NFD spellings from colliding on extraction targets.
            portable_key = unicodedata.normalize("NFC", name).casefold()
            if portable_key in portable_names:
                raise RuntimeError(
                    "case/Unicode-normalization manifest path collision: "
                    f"{portable_names[portable_key]!r} and {name!r}"
                )
            normalized_parts = portable_key.split("/")
            for index in range(1, len(normalized_parts)):
                parent_key = "/".join(normalized_parts[:index])
                if parent_key in portable_names:
                    raise RuntimeError(
                        "file/directory manifest path collision: "
                        f"{portable_names[parent_key]!r} is a parent of {name!r}"
                    )
            for existing_key, existing_name in portable_names.items():
                if existing_key.startswith(portable_key + "/"):
                    raise RuntimeError(
                        "file/directory manifest path collision: "
                        f"{name!r} is a parent of {existing_name!r}"
                    )
            portable_names[portable_key] = name
            manifest_hashes[name] = digest
        manifest_paths = set(manifest_hashes)
        expected = manifest_paths | {"BUILD_MANIFEST.sha256"}
        actual = set(members)
        if actual != expected:
            raise RuntimeError(
                "archive/manifest coverage mismatch: "
                f"missing={sorted(expected - actual)[:10]}, extra={sorted(actual - expected)[:10]}"
            )
        for name, expected_digest in manifest_hashes.items():
            actual_digest = hashlib.sha256(archive.read(name)).hexdigest()
            if actual_digest != expected_digest:
                raise RuntimeError(f"manifest hash mismatch: {name}")
        return len(members), members



def verify_extracted_archive(path: Path) -> tuple[int, list[str]]:
    """Verify ZIP contents after extracting them on the current host."""
    member_count, members = verify_archive(path)
    expected = set(members)
    with tempfile.TemporaryDirectory(prefix="qe-release-extract-") as temp:
        destination = Path(temp)
        with zipfile.ZipFile(path) as archive:
            payload_hashes = {
                name: hashlib.sha256(archive.read(name)).hexdigest()
                for name in members
            }
            archive.extractall(destination)
        extracted = {
            item.relative_to(destination).as_posix()
            for item in destination.rglob("*") if item.is_file()
        }
        if extracted != expected:
            raise RuntimeError(
                "extracted archive coverage mismatch: "
                f"missing={sorted(expected - extracted)[:10]}, "
                f"extra={sorted(extracted - expected)[:10]}"
            )
        for name in members:
            target = destination.joinpath(*name.split("/"))
            if target.is_symlink() or not target.is_file():
                raise RuntimeError(f"extracted member is not a regular file: {name}")
            if sha256(target) != payload_hashes[name]:
                raise RuntimeError(f"extracted payload digest mismatch: {name}")
    return member_count, members


def build_candidate(root: Path, output: Path, manifest_output: Path | None = None) -> dict:
    root = root.resolve()
    output = output.resolve()
    record = output.with_suffix(output.suffix + ".sha256.txt")
    builder = root / "scripts" / "build_release.py"
    if output.exists():
        raise FileExistsError(f"candidate archive already exists: {output}")
    if record.exists():
        raise FileExistsError(f"candidate verification record already exists: {record}")
    if manifest_output is not None:
        manifest_output = manifest_output.resolve()
        if manifest_output in (output, record):
            raise RuntimeError("archive, verification record, and detached manifest outputs must differ")
        if manifest_output.exists():
            raise FileExistsError(f"detached manifest already exists: {manifest_output}")
        try:
            manifest_output.relative_to(root)
        except ValueError:
            pass
        else:
            raise RuntimeError("detached manifest output must be outside the release tree")
    if not builder.is_file():
        raise RuntimeError(f"release builder not found: {builder}")
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="qe-phase231-") as temp:
        temp_root = Path(temp)
        first, second = temp_root / "candidate-a.zip", temp_root / "candidate-b.zip"
        first_manifest = temp_root / "manifest-a.sha256"
        second_manifest = temp_root / "manifest-b.sha256"
        for target, detached in ((first, first_manifest), (second, second_manifest)):
            command = [sys.executable, str(builder), "--root", str(root), "--output", str(target)]
            if manifest_output is not None:
                command.extend(("--manifest-output", str(detached)))
            subprocess.run(command, check=True, capture_output=True, text=True, timeout=180)
        first_hash, second_hash = sha256(first), sha256(second)
        detached_bytes = None
        if manifest_output is not None:
            detached_bytes = first_manifest.read_bytes()
            if detached_bytes != second_manifest.read_bytes():
                raise RuntimeError("detached manifest reproducibility failure")
        if first_hash != second_hash:
            raise RuntimeError(f"reproducibility failure: {first_hash} != {second_hash}")
        members, _ = verify_extracted_archive(first)
        # Stage beside the destination, then publish with an atomic no-clobber
        # hard link. This closes the preflight-check/copy race and never exposes
        # a partially copied candidate at the final path.
        staged_fd, staged_name = tempfile.mkstemp(
            prefix=f".{output.name}.", suffix=".staged", dir=output.parent
        )
        staged = Path(staged_name)
        try:
            with os.fdopen(staged_fd, "wb") as destination, first.open("rb") as source:
                shutil.copyfileobj(source, destination)
                destination.flush()
                os.fsync(destination.fileno())
            os.link(staged, output)
        finally:
            staged.unlink(missing_ok=True)
    # Verify the exact copied artifact, not only the temporary build.
    copied_members, _ = verify_extracted_archive(output)
    final_hash = sha256(output)
    if final_hash != first_hash or copied_members != members:
        raise RuntimeError("copied candidate differs from verified build")
    if manifest_output is not None:
        with zipfile.ZipFile(output) as archive:
            embedded_manifest = archive.read("BUILD_MANIFEST.sha256")
        if detached_bytes != embedded_manifest:
            raise RuntimeError("detached manifest differs from the verified archive manifest")
        publish_bytes_no_clobber(manifest_output, detached_bytes)
    record_text = (
        "QuantEngine CI release candidate verification\n"
        f"Artifact: {output.name}\nSHA-256: {final_hash}\n"
        f"Bytes: {output.stat().st_size}\nArchive members: {copied_members}\n"
        "Reproducible second build: PASS\nZIP integrity: PASS\nHost extraction: PASS\n"
        "Manifest coverage: PASS\nManifest payload digests: PASS\nSecret-file exclusion: PASS\n"
    )
    publish_bytes_no_clobber(record, record_text.encode("utf-8"))
    return {"artifact": str(output), "sha256": final_hash,
            "bytes": output.stat().st_size, "members": copied_members,
            "record": str(record)}


def verify_detached_record(artifact: Path, record: Path) -> dict:
    """Verify a detached record against the exact artifact bytes on disk."""
    artifact = artifact.resolve()
    record = record.resolve()
    if not artifact.is_file():
        raise RuntimeError(f"artifact not found: {artifact}")
    if not record.is_file():
        raise RuntimeError(f"detached record not found: {record}")
    if record.stat().st_size > 16 * 1024:
        raise RuntimeError("detached record exceeds the 16 KiB size limit")
    lines = record.read_text(encoding="utf-8").splitlines()
    if not lines or lines[0] != "QuantEngine CI release candidate verification":
        raise RuntimeError("detached record header is missing or invalid")
    fields: dict[str, str] = {}
    ordered_keys: list[str] = []
    for line in lines[1:]:
        if not line or ": " not in line:
            raise RuntimeError(f"malformed detached-record line: {line!r}")
        key, value = line.split(": ", 1)
        if not key or key.strip() != key or not value or value.strip() != value:
            raise RuntimeError(f"non-canonical detached-record field: {line!r}")
        if key in fields:
            raise RuntimeError(f"duplicate detached-record field: {key}")
        fields[key] = value
        ordered_keys.append(key)
    legacy_order = [
        "Artifact", "SHA-256", "Bytes", "Archive members",
        "Reproducible second build", "ZIP integrity", "Manifest coverage",
        "Manifest payload digests", "Secret-file exclusion",
    ]
    extraction_order = [
        "Artifact", "SHA-256", "Bytes", "Archive members",
        "Reproducible second build", "ZIP integrity", "Host extraction",
        "Manifest coverage", "Manifest payload digests", "Secret-file exclusion",
    ]
    expected_key_sets = (set(legacy_order), set(extraction_order))
    if set(ordered_keys) not in expected_key_sets:
        expected = set(legacy_order)
        missing = expected - set(ordered_keys)
        unexpected = set(ordered_keys) - set(extraction_order)
        raise RuntimeError(
            f"detached record field mismatch: missing={sorted(missing)}, "
            f"unexpected={sorted(unexpected)}"
        )
    if ordered_keys not in (legacy_order, extraction_order):
        raise RuntimeError("detached record fields are out of canonical order")
    expected_name = fields["Artifact"]
    actual_hash = sha256(artifact)
    actual_bytes = artifact.stat().st_size
    if expected_name != artifact.name:
        raise RuntimeError(f"artifact name mismatch: record={expected_name!r}, actual={artifact.name!r}")
    if fields.get("SHA-256") != actual_hash:
        raise RuntimeError("detached SHA-256 does not match artifact")
    if fields.get("Bytes") != str(actual_bytes):
        raise RuntimeError("detached byte count does not match artifact")
    member_count, _ = verify_extracted_archive(artifact)
    if fields.get("Archive members") != str(member_count):
        raise RuntimeError("detached archive member count does not match artifact")
    for label in ("Reproducible second build", "ZIP integrity",
                  "Manifest coverage", "Manifest payload digests", "Secret-file exclusion"):
        if fields.get(label) != "PASS":
            raise RuntimeError(f"detached record missing PASS for {label}")
    if "Host extraction" in fields and fields["Host extraction"] != "PASS":
        raise RuntimeError("detached record missing PASS for Host extraction")
    return {"artifact": str(artifact), "sha256": actual_hash,
            "bytes": actual_bytes, "members": member_count, "record": str(record),
            "detached_record": "PASS"}


def verify_detached_manifest(artifact: Path, manifest: Path) -> dict:
    """Verify detached manifest bytes against the archive's embedded manifest."""
    artifact = artifact.resolve()
    manifest = manifest.resolve()
    if not artifact.is_file():
        raise RuntimeError(f"artifact not found: {artifact}")
    if not manifest.is_file():
        raise RuntimeError(f"detached manifest not found: {manifest}")
    if manifest.stat().st_size > 16 * 1024 * 1024:
        raise RuntimeError("detached manifest exceeds the 16 MiB size limit")
    verify_archive(artifact)
    with zipfile.ZipFile(artifact) as archive:
        embedded = archive.read("BUILD_MANIFEST.sha256")
    detached = manifest.read_bytes()
    if detached != embedded:
        raise RuntimeError("detached manifest does not match the archive's embedded BUILD_MANIFEST.sha256")
    return {
        "artifact": str(artifact),
        "artifact_sha256": sha256(artifact),
        "manifest": str(manifest),
        "manifest_sha256": hashlib.sha256(detached).hexdigest(),
        "manifest_bytes": len(detached),
        "detached_manifest_match": True,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("."))
    parser.add_argument("--output", type=Path)
    parser.add_argument(
        "--manifest-output", type=Path,
        help="emit a detached versioned manifest while building a reproducible candidate",
    )
    parser.add_argument("--verify-record", type=Path, help="verify this artifact against --record")
    parser.add_argument("--verify-manifest", type=Path, help="verify a detached manifest against --artifact")
    parser.add_argument("--artifact", type=Path, help="archive used with --verify-manifest")
    parser.add_argument("--record", type=Path, help="detached record path used with --verify-record")
    args = parser.parse_args()
    try:
        if args.verify_record is not None:
            if (args.output is not None or args.record is None or args.manifest_output is not None
                    or args.verify_manifest is not None or args.artifact is not None):
                parser.error("--verify-record requires --record and cannot be combined with build or manifest-verification arguments")
            result = verify_detached_record(args.verify_record, args.record)
        elif args.verify_manifest is not None:
            if (args.artifact is None or args.output is not None or args.record is not None
                    or args.manifest_output is not None):
                parser.error("--verify-manifest requires --artifact and cannot be combined with build or record-verification arguments")
            result = verify_detached_manifest(args.artifact, args.verify_manifest)
        else:
            if args.artifact is not None:
                parser.error("--artifact is only valid with --verify-manifest")
            if args.output is None:
                parser.error("--output is required unless --verify-record is used")
            if args.record is not None:
                parser.error("--record is only valid with --verify-record")
            result = build_candidate(args.root, args.output, args.manifest_output)
    except Exception as exc:
        print(f"release candidate verification FAILED: {exc}", file=sys.stderr)
        return 1
    for key, value in result.items():
        print(f"{key}: {value}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
