"""Deterministic release builder (Phase155).

Frozen ordering rule, enforced here so it cannot be got wrong by hand:

    1. regenerate BUILD_MANIFEST.sha256 over the quiesced tree
    2. verify the manifest
    3. pack the tree (manifest included; exclusions = manifest contract)
    4. assert member coverage: members == manifest paths + the manifest
    5. print the final SHA-256 (to be recorded in a DETACHED record only)

An archive cannot contain a truthful hash of itself, so the builder never
writes the output hash anywhere inside the tree. Exclusions mirror
``scripts/generate_manifest.py`` exactly.

Usage:
    python scripts/build_release.py --root . --output ../out.zip
    python scripts/build_release.py --root . --output ../out.zip \
        --manifest-output ../release-baselines/BUILD_MANIFEST_PHASE-NNN.sha256
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import sys
import zipfile
from pathlib import Path

MANIFEST_NAME = "BUILD_MANIFEST.sha256"


def _load_manifest_module():
    spec = importlib.util.spec_from_file_location(
        "qe_manifest", Path(__file__).resolve().parent / "generate_manifest.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def build(root: Path, output: Path, manifest_output: Path | None = None) -> dict:
    mod = _load_manifest_module()
    root = root.resolve()
    output = output.resolve()
    detached_manifest = manifest_output is not None
    if detached_manifest:
        manifest_output = manifest_output.resolve()
        if manifest_output == output:
            raise ValueError("archive and detached manifest outputs must differ")
        for candidate, label in ((output, "archive"), (manifest_output, "detached manifest")):
            try:
                candidate.relative_to(root)
            except ValueError:
                pass
            else:
                raise ValueError(f"{label} output must be outside the release tree in detached mode")

    # 1. regenerate + 2. verify. Detached mode deliberately leaves the
    # historical in-tree BUILD_MANIFEST.sha256 untouched and packages the
    # freshly generated manifest bytes as a virtual archive member.
    # newline="\n" is deliberate: the packed manifest's bytes must equal a
    # fresh generation on every platform.  Text-mode here translated "\n" to
    # CRLF on Windows, so the revision-1 archive shipped a manifest that a
    # platform using LF conventions could not reproduce byte-for-byte (the
    # audit's F-03).
    manifest_text = mod.generate(root)
    if detached_manifest:
        manifest_path = manifest_output
        # Detached manifests are versioned release records. Refuse to
        # replace an existing record: a repeated build must choose a new
        # versioned path rather than silently rewriting historical evidence.
        if manifest_path.exists():
            raise FileExistsError(
                f"detached manifest already exists; refusing to overwrite: {manifest_path}"
            )
        manifest_path.parent.mkdir(parents=True, exist_ok=True)
        manifest_path.write_text(manifest_text, encoding="utf-8", newline="\n")
    else:
        manifest_path = root / MANIFEST_NAME
        manifest_path.write_text(manifest_text, encoding="utf-8", newline="\n")
    problems = mod.verify(root, manifest_path)
    if problems:
        raise SystemExit("manifest verify failed: %s" % problems)

    # 3. pack
    covered = set(mod.package_files(root))
    output.parent.mkdir(parents=True, exist_ok=True)
    # Normalize ZIP metadata as well as member ordering. ``ZipFile.write``
    # copies each source file's mtime and platform-specific mode bits, so two
    # otherwise identical builds can have different hashes. A fixed DOS-era
    # timestamp (the ZIP format minimum) and normalized regular-file mode make
    # the archive reproducible across repeated builds and operating systems.
    fixed_timestamp = (1980, 1, 1, 0, 0, 0)
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED,
                         compresslevel=9) as z:
        for rel in sorted(covered) + [MANIFEST_NAME]:
            info = zipfile.ZipInfo(rel, date_time=fixed_timestamp)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.create_system = 3  # Unix; normalized regular-file permissions
            info.external_attr = (0o100644 & 0xFFFF) << 16
            info.flag_bits |= 0x800  # UTF-8 filenames
            payload = manifest_text.encode("utf-8") if rel == MANIFEST_NAME else (root / rel).read_bytes()
            z.writestr(info, payload, compress_type=zipfile.ZIP_DEFLATED,
                       compresslevel=9)

    # 4. coverage assert
    members = set(zipfile.ZipFile(output).namelist())
    extra = members - covered - {MANIFEST_NAME}
    missing = covered - members
    if extra or missing:
        raise SystemExit("coverage mismatch extra=%s missing=%s"
                         % (sorted(extra), sorted(missing)))

    # 5. detached hash (never written into the tree)
    digest = hashlib.sha256(output.read_bytes()).hexdigest()
    return {"output": str(output), "sha256": digest,
            "members": len(members), "manifest_entries": len(covered),
            "bytes": output.stat().st_size}


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root", type=Path, default=Path("."))
    p.add_argument("--output", type=Path, required=True)
    p.add_argument(
        "--manifest-output", type=Path,
        help="write a fresh detached manifest without changing the historical in-tree manifest",
    )
    args = p.parse_args(argv)
    info = build(
        args.root.resolve(), args.output.resolve(),
        args.manifest_output.resolve() if args.manifest_output else None,
    )
    for k, v in info.items():
        print("%s: %s" % (k, v))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
