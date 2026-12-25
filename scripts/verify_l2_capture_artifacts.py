"""Independently verify the byte integrity and evidence claims of an L2 capture.

This verifier is offline and read-only. It never connects to an exchange or writes
orders. Integrity success does not itself establish a VERIFIED_24H evidence verdict.
"""
from __future__ import annotations

import argparse
from datetime import datetime
from contextlib import contextmanager
import hashlib
import json
import math
import os
import re
import stat
import sys
import time
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

_HEX64 = re.compile(r"[0-9a-f]{64}")
_MAX_SUMMARY_BYTES = 1024 * 1024
_MAX_JSONL_RECORD_BYTES = 1024 * 1024
_MAX_RAW_CAPTURE_BYTES = 10 * 1024 * 1024 * 1024
_MAX_RAW_CAPTURE_FRAMES = 10_000_000
_MAX_VERIFICATION_CPU_SECONDS = 900.0


class CaptureVerificationError(ValueError):
    """Raised when a capture artifact is missing, unsafe, or inconsistent."""


def _close_descriptor(descriptor: int, label: str) -> None:
    """Close a descriptor without masking an exception already being handled."""
    active_exception = sys.exc_info()[0] is not None
    try:
        os.close(descriptor)
    except Exception as exc:
        if active_exception:
            return
        raise CaptureVerificationError(f"{label} descriptor could not be closed") from exc


@contextmanager
def _managed_binary_stream(stream: Any, label: str):
    """Close a binary stream once without masking an active verification error."""
    try:
        yield stream
    except BaseException:
        try:
            stream.close()
        except BaseException:
            pass
        raise
    else:
        try:
            stream.close()
        except Exception as exc:
            raise CaptureVerificationError(f"{label} stream could not be closed") from exc


def _read_summary_bytes(stream: Any) -> bytes:
    """Read the bounded summary payload and normalize stream read failures."""
    try:
        return stream.read(_MAX_SUMMARY_BYTES + 1)
    except (OSError, NotImplementedError, TypeError) as exc:
        raise CaptureVerificationError("Summary JSON could not be read") from exc


def _read_jsonl_line(stream: Any, record_number: int) -> bytes:
    """Read one bounded JSONL line and normalize filesystem read failures."""
    try:
        return stream.readline(_MAX_JSONL_RECORD_BYTES + 1)
    except (OSError, NotImplementedError, TypeError) as exc:
        raise CaptureVerificationError(
            f"JSONL record {record_number + 1} could not be read"
        ) from exc


def _supports_no_follow_open() -> bool:
    """Whether this platform exposes O_NOFOLLOW for race-resistant opens."""
    return hasattr(os, "O_NOFOLLOW")


def _open_regular_file_no_follow(path: Path, label: str, directory_fd: int | None = None):
    """Open a regular file without following a final-component symlink.

    When directory_fd is supplied, resolve the basename relative to the already
    opened capture directory so later path replacement cannot redirect the read.
    """
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
    try:
        if directory_fd is None:
            descriptor = os.open(path, flags)
        else:
            descriptor = os.open(path.name, flags, dir_fd=directory_fd)
    except (OSError, NotImplementedError, TypeError) as exc:
        raise CaptureVerificationError(f"{label} secure open is unavailable or unsafe") from exc
    try:
        try:
            opened = os.fstat(descriptor)
        except (OSError, NotImplementedError, TypeError) as exc:
            raise CaptureVerificationError(
                f"{label} metadata could not be inspected after secure open"
            ) from exc
        if not stat.S_ISREG(opened.st_mode):
            raise CaptureVerificationError(f"{label} must be a regular, non-symlink file")
        if getattr(opened, "st_nlink", 1) != 1:
            raise CaptureVerificationError(f"{label} must not have multiple hard links")
        if not _supports_no_follow_open():
            try:
                if directory_fd is None:
                    current = os.lstat(path)
                else:
                    current = os.stat(path.name, dir_fd=directory_fd, follow_symlinks=False)
            except (OSError, NotImplementedError, TypeError) as exc:
                raise CaptureVerificationError(
                    f"{label} secure-open identity recheck is unavailable"
                ) from exc
            if stat.S_ISLNK(current.st_mode) or (opened.st_dev, opened.st_ino) != (current.st_dev, current.st_ino):
                raise CaptureVerificationError(f"{label} changed during secure open")
        return os.fdopen(descriptor, "rb")
    except Exception:
        _close_descriptor(descriptor, label)
        raise


def _file_identity(metadata: os.stat_result) -> tuple[int, int, int, int, int, int, int]:
    """Return descriptor metadata that detects replacement or in-place mutation."""
    return (
        metadata.st_dev,
        metadata.st_ino,
        metadata.st_mode,
        getattr(metadata, "st_nlink", 1),
        metadata.st_size,
        getattr(metadata, "st_mtime_ns", int(metadata.st_mtime * 1_000_000_000)),
        getattr(metadata, "st_ctime_ns", int(metadata.st_ctime * 1_000_000_000)),
    )


def _initial_file_identity(stream: Any, label: str) -> tuple[int, int, int, int, int, int, int]:
    """Read initial descriptor metadata or fail with a verifier-specific error."""
    try:
        return _file_identity(os.fstat(stream.fileno()))
    except (OSError, NotImplementedError, TypeError) as exc:
        raise CaptureVerificationError(f"{label} metadata could not be inspected before reading") from exc


def _assert_file_unchanged(stream: Any, initial_identity: tuple[int, int, int, int, int, int, int], label: str) -> None:
    """Fail closed if an opened artifact changed while its bytes were being read."""
    try:
        current_identity = _file_identity(os.fstat(stream.fileno()))
    except (OSError, NotImplementedError, TypeError) as exc:
        raise CaptureVerificationError(f"{label} metadata could not be rechecked after reading") from exc
    if current_identity != initial_identity:
        raise CaptureVerificationError(f"{label} changed while being verified")




def _assert_path_names_open_file(path: Path, stream: Any, label: str, directory_fd: int | None = None) -> None:
    """Reject a pathname that no longer names the descriptor we actually read."""
    try:
        if directory_fd is None:
            current = os.stat(path, follow_symlinks=False)
        else:
            current = os.stat(path.name, dir_fd=directory_fd, follow_symlinks=False)
        opened = os.fstat(stream.fileno())
    except (OSError, NotImplementedError, TypeError) as exc:
        raise CaptureVerificationError(f"{label} path could not be rechecked after reading") from exc
    if (
        stat.S_ISLNK(current.st_mode)
        or not stat.S_ISREG(current.st_mode)
        or getattr(current, "st_nlink", 1) != 1
        or (current.st_dev, current.st_ino) != (opened.st_dev, opened.st_ino)
    ):
        raise CaptureVerificationError(f"{label} path no longer names the opened file")



def _assert_path_names_open_directory(path: Path, directory_fd: int) -> None:
    """Ensure the supplied directory path still names the anchored directory."""
    try:
        current = os.stat(path, follow_symlinks=False)
        opened = os.fstat(directory_fd)
    except (OSError, NotImplementedError, TypeError) as exc:
        raise CaptureVerificationError("Summary directory path could not be rechecked") from exc
    if (
        stat.S_ISLNK(current.st_mode)
        or not stat.S_ISDIR(current.st_mode)
        or (current.st_dev, current.st_ino) != (opened.st_dev, opened.st_ino)
    ):
        raise CaptureVerificationError("Summary directory path no longer names the opened directory")

def _reject_duplicate_json_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    """Reject ambiguous JSON objects instead of silently keeping the last key."""
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise CaptureVerificationError(f"Duplicate JSON object key: {key}")
        result[key] = value
    return result


def _reject_nonfinite_json_constant(value: str) -> None:
    """Reject JavaScript-style NaN/Infinity tokens accepted by Python's JSON parser."""
    raise CaptureVerificationError(f"Non-finite JSON numeric constant: {value}")


_MAX_JSON_INTEGER_DIGITS = 128
_MAX_JSON_FLOAT_TOKEN_CHARS = 128
_MAX_JSON_STRING_CHARS = 65_536
_MAX_JSON_KEY_CHARS = 4_096
_MAX_DECIMAL_EXPONENT = 1_000
_MAX_SYMBOL_CHARS = 128


def _parse_bounded_json_int(value: str) -> int:
    """Reject oversized integer tokens before constructing arbitrary-precision ints."""
    digits = value[1:] if value.startswith("-") else value
    if len(digits) > _MAX_JSON_INTEGER_DIGITS:
        raise CaptureVerificationError("JSON integer exceeds verifier digit limit")
    return int(value)


def _parse_finite_json_float(value: str) -> float:
    """Reject oversized or non-finite JSON float tokens before accepting their value."""
    if len(value) > _MAX_JSON_FLOAT_TOKEN_CHARS:
        raise CaptureVerificationError("JSON float exceeds verifier token-length limit")
    parsed = float(value)
    if not math.isfinite(parsed):
        raise CaptureVerificationError(f"Non-finite JSON numeric value: {value}")
    return parsed


_MAX_JSON_NESTING_DEPTH = 64
_MAX_JSON_CONTAINER_ITEMS = 8192
_MAX_JSON_NODES = 100_000


def _validate_json_structure(value: Any, context: str) -> None:
    """Bound parsed JSON depth, aggregate nodes, and individual container sizes."""
    pending: list[tuple[Any, int]] = [(value, 0)]
    node_count = 0
    while pending:
        current, depth = pending.pop()
        node_count += 1
        if node_count > _MAX_JSON_NODES:
            raise CaptureVerificationError(f"{context} exceeds verifier JSON node limit")
        if depth > _MAX_JSON_NESTING_DEPTH:
            raise CaptureVerificationError(f"{context} exceeds verifier JSON nesting limit")
        if isinstance(current, str) and len(current) > _MAX_JSON_STRING_CHARS:
            raise CaptureVerificationError(f"{context} exceeds verifier JSON string length limit")
        if isinstance(current, dict):
            if len(current) > _MAX_JSON_CONTAINER_ITEMS:
                raise CaptureVerificationError(f"{context} exceeds verifier JSON object member limit")
            node_count += len(current)  # Include object keys in the aggregate complexity budget.
            if node_count > _MAX_JSON_NODES:
                raise CaptureVerificationError(f"{context} exceeds verifier JSON node limit")
            for key in current:
                if len(key) > _MAX_JSON_KEY_CHARS:
                    raise CaptureVerificationError(f"{context} exceeds verifier JSON object key length limit")
            pending.extend((child, depth + 1) for child in current.values())
        elif isinstance(current, list):
            if len(current) > _MAX_JSON_CONTAINER_ITEMS:
                raise CaptureVerificationError(f"{context} exceeds verifier JSON array item limit")
            pending.extend((child, depth + 1) for child in current)


def _validate_accepted_book_levels(raw: dict[str, Any], record_number: int) -> None:
    """Validate accepted book levels, allowing zero-size update entries as deletions."""
    action = raw.get("action", "update")
    if action not in {"snapshot", "update"}:
        raise CaptureVerificationError(f"JSONL record {record_number} has invalid book action")
    for side in ("b", "a"):
        levels = raw.get(side)
        if not isinstance(levels, list):
            raise CaptureVerificationError(
                f"JSONL record {record_number} accepted order book has invalid {side} levels"
            )
        for level_number, level in enumerate(levels, start=1):
            if not isinstance(level, list) or len(level) != 2:
                raise CaptureVerificationError(
                    f"JSONL record {record_number} accepted {side} level {level_number} must be a price/size pair"
                )
            for field, value in zip(("price", "size"), level):
                if isinstance(value, bool) or not isinstance(value, (str, int, float)):
                    raise CaptureVerificationError(
                        f"JSONL record {record_number} accepted {side} level {level_number} has invalid {field}"
                    )
                text_value = str(value)
                if not text_value or text_value != text_value.strip() or len(text_value) > 128:
                    raise CaptureVerificationError(
                        f"JSONL record {record_number} accepted {side} level {level_number} has invalid {field}"
                    )
                try:
                    parsed = Decimal(text_value)
                except InvalidOperation as exc:
                    raise CaptureVerificationError(
                        f"JSONL record {record_number} accepted {side} level {level_number} has invalid {field}"
                    ) from exc
                invalid_sign = parsed <= 0 if field == "price" else (
                    parsed < 0 or (parsed == 0 and action == "snapshot")
                )
                if not parsed.is_finite() or invalid_sign or abs(parsed.adjusted()) > _MAX_DECIMAL_EXPONENT:
                    requirement = "positive" if field == "price" or action == "snapshot" else "non-negative"
                    raise CaptureVerificationError(
                        f"JSONL record {record_number} accepted {side} level {level_number} {field} must be finite and {requirement}"
                    )


def _validate_capture_event_diagnostics(summary: dict[str, Any]) -> None:
    """Validate the optional lifecycle trace without treating it as proof of a clean capture."""
    diagnostics = summary.get("capture_event_diagnostics")
    if diagnostics is None:
        return  # Backward-compatible verification for pre-diagnostics archives.
    if not isinstance(diagnostics, dict) or diagnostics.get("schema_version") != 1:
        raise CaptureVerificationError("Capture event diagnostics schema is unsupported")
    events = diagnostics.get("events")
    count = diagnostics.get("event_count")
    dropped = diagnostics.get("dropped_events")
    complete = diagnostics.get("complete")
    if (not isinstance(events, list) or len(events) > 2_000
            or type(count) is not int or count != len(events)
            or type(dropped) is not int or dropped < 0
            or type(complete) is not bool):
        raise CaptureVerificationError("Capture event diagnostics counters are inconsistent")
    if (complete and dropped != 0) or (not complete and dropped == 0):
        raise CaptureVerificationError("Capture diagnostics completeness and drop count disagree")
    allowed = {"transport_connected", "transport_disconnected",
               "symbol_stale_started", "symbol_stale_recovered"}
    previous_mono = -1
    for index, event in enumerate(events):
        if not isinstance(event, dict) or event.get("event_index") != index:
            raise CaptureVerificationError("Capture event indices are not contiguous")
        event_type = event.get("event_type")
        epoch = event.get("connection_epoch")
        mono = event.get("receipt_mono_ns")
        if event_type not in allowed or type(epoch) is not int or epoch < 0:
            raise CaptureVerificationError("Capture event type or connection epoch is invalid")
        if type(mono) is not int or mono < previous_mono:
            raise CaptureVerificationError("Capture event monotonic receipts are not ordered")
        previous_mono = mono
        timestamp = event.get("timestamp_utc")
        try:
            parsed = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
        except (AttributeError, TypeError, ValueError) as exc:
            raise CaptureVerificationError("Capture event UTC timestamp is invalid") from exc
        offset = parsed.utcoffset() if parsed.tzinfo is not None else None
        if offset is None or offset.total_seconds() != 0:
            raise CaptureVerificationError("Capture event timestamp must be timezone-aware UTC")
        symbol = event.get("symbol")
        reason = event.get("reason")
        if event_type.startswith("symbol_"):
            if not isinstance(symbol, str) or not symbol.strip():
                raise CaptureVerificationError("Symbol freshness event has no symbol")
        elif symbol is not None:
            raise CaptureVerificationError("Transport event must not carry a symbol")
        if reason is not None and not isinstance(reason, str):
            raise CaptureVerificationError("Capture event reason must be text or null")
        if event_type == "transport_disconnected" and (not isinstance(reason, str) or not reason):
            raise CaptureVerificationError("Transport disconnect event requires a reason")
    if not complete:
        checks = summary.get("continuity_checks")
        if (not isinstance(checks, dict)
                or checks.get("capture_event_diagnostics_complete") is not False
                or summary.get("continuity_evidence_verdict") == "VERIFIED_24H"):
            raise CaptureVerificationError("Incomplete event diagnostics cannot support a verified capture verdict")


def _verify_capture_in_directory(summary_path: Path, directory_fd: int | None) -> dict[str, Any]:
    summary_path = Path(summary_path)
    verification_cpu_started = time.process_time()
    try:
        with _managed_binary_stream(_open_regular_file_no_follow(summary_path, "Summary", directory_fd), "Summary") as summary_stream:
            initial_summary_identity = _initial_file_identity(summary_stream, "Summary")
            summary_bytes = _read_summary_bytes(summary_stream)
            _assert_file_unchanged(summary_stream, initial_summary_identity, "Summary")
            _assert_path_names_open_file(summary_path, summary_stream, "Summary", directory_fd)
        if len(summary_bytes) > _MAX_SUMMARY_BYTES:
            raise CaptureVerificationError("Summary JSON exceeds verifier byte limit")
        summary = json.loads(summary_bytes.decode("utf-8"), object_pairs_hook=_reject_duplicate_json_keys, parse_constant=_reject_nonfinite_json_constant, parse_float=_parse_finite_json_float, parse_int=_parse_bounded_json_int)
    except CaptureVerificationError:
        raise
    except RecursionError as exc:
        raise CaptureVerificationError("Summary JSON nesting exceeds verifier limit") from exc
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise CaptureVerificationError(f"Cannot read summary JSON: {exc}") from exc
    if time.process_time() - verification_cpu_started > _MAX_VERIFICATION_CPU_SECONDS:
        raise CaptureVerificationError("Artifact verification exceeded CPU-time budget")
    _validate_json_structure(summary, "Summary JSON")
    if not isinstance(summary, dict):
        raise CaptureVerificationError("Summary root must be a JSON object")
    _validate_capture_event_diagnostics(summary)

    raw_name = summary.get("raw_capture_file")
    if (
        not isinstance(raw_name, str)
        or not raw_name
        or raw_name in {".", ".."}
        or any(separator in raw_name for separator in ("/", chr(92), ":", chr(0)))
        or Path(raw_name).name != raw_name
    ):
        raise CaptureVerificationError("raw_capture_file must be a portable basename within the summary directory")
    raw_path = Path(raw_name)

    expected_hash = summary.get("raw_capture_sha256")
    if not isinstance(expected_hash, str) or not _HEX64.fullmatch(expected_hash):
        raise CaptureVerificationError("Summary raw_capture_sha256 is missing or malformed")
    digest = hashlib.sha256()
    byte_count = 0
    frame_count = 0
    rejected_persisted = 0
    previous_receipt_mono_ns = 0
    previous_connection_epoch = -1
    connection_epochs_seen: set[int] = set()
    symbol_counts: dict[str, dict[str, int]] = {}
    accepted_sequences: dict[str, int] = {}
    highest_accepted_sequences: dict[str, int] = {}
    accepted_snapshots_by_epoch: dict[str, dict[str, int]] = {}
    with _managed_binary_stream(_open_regular_file_no_follow(raw_path, "Raw capture", directory_fd), "Raw capture") as stream:
        initial_raw_identity = _initial_file_identity(stream, "Raw capture")
        number = 0
        while True:
            line = _read_jsonl_line(stream, number)
            if not line:
                break
            number += 1
            if len(line) > _MAX_JSONL_RECORD_BYTES:
                raise CaptureVerificationError(f"JSONL record {number} exceeds verifier byte limit")
            byte_count += len(line)
            if byte_count > _MAX_RAW_CAPTURE_BYTES:
                raise CaptureVerificationError("Raw capture exceeds verifier total byte limit")
            if frame_count >= _MAX_RAW_CAPTURE_FRAMES:
                raise CaptureVerificationError("Raw capture exceeds verifier frame-count limit")
            digest.update(line)
            if time.process_time() - verification_cpu_started > _MAX_VERIFICATION_CPU_SECONDS:
                raise CaptureVerificationError("Artifact verification exceeded CPU-time budget")
            if not line.endswith(b"\n"):
                raise CaptureVerificationError(f"JSONL record {number} is not LF terminated")
            try:
                record = json.loads(line, object_pairs_hook=_reject_duplicate_json_keys, parse_constant=_reject_nonfinite_json_constant, parse_float=_parse_finite_json_float, parse_int=_parse_bounded_json_int)
            except CaptureVerificationError as exc:
                raise CaptureVerificationError(f"JSONL record {number} is invalid: {exc}") from exc
            except RecursionError as exc:
                raise CaptureVerificationError(f"JSONL record {number} exceeds verifier nesting limit") from exc
            except (UnicodeError, json.JSONDecodeError) as exc:
                raise CaptureVerificationError(f"JSONL record {number} is invalid: {exc}") from exc
            if time.process_time() - verification_cpu_started > _MAX_VERIFICATION_CPU_SECONDS:
                raise CaptureVerificationError("Artifact verification exceeded CPU-time budget")
            _validate_json_structure(record, f"JSONL record {number}")
            if not isinstance(record, dict):
                raise CaptureVerificationError(f"JSONL record {number} must be an object")
            connection_epoch = record.get("connection_epoch")
            if type(connection_epoch) is not int or connection_epoch < 0:
                raise CaptureVerificationError(f"JSONL record {number} has invalid connection epoch")
            if connection_epoch not in connection_epochs_seen:
                if connection_epoch <= previous_connection_epoch:
                    raise CaptureVerificationError(f"JSONL record {number} has duplicate or regressing connection epoch")
                connection_epochs_seen.add(connection_epoch)
                previous_connection_epoch = connection_epoch
                accepted_sequences.clear()
            if type(record.get("receipt_mono_ns")) is not int or record["receipt_mono_ns"] <= 0:
                raise CaptureVerificationError(f"JSONL record {number} has invalid monotonic receipt time")
            receipt_mono_ns = record["receipt_mono_ns"]
            if receipt_mono_ns <= previous_receipt_mono_ns and frame_count > 0:
                raise CaptureVerificationError(f"JSONL record {number} has non-increasing monotonic receipt time")
            previous_receipt_mono_ns = receipt_mono_ns
            if type(record.get("receipt_utc_ns")) is not int or record["receipt_utc_ns"] <= 0:
                raise CaptureVerificationError(f"JSONL record {number} has invalid UTC receipt time")
            raw = record.get("raw")
            if not isinstance(raw, dict) or raw.get("type") != "ob_updates":
                raise CaptureVerificationError(f"JSONL record {number} is not an order-book update")
            symbol = raw.get("sy")
            sequence = raw.get("seq")
            venue_timestamp_us = raw.get("ts")
            if not isinstance(symbol, str) or not symbol or len(symbol) > _MAX_SYMBOL_CHARS or symbol != symbol.strip():
                raise CaptureVerificationError(f"JSONL record {number} has invalid symbol")
            if type(sequence) is not int or sequence <= 0:
                raise CaptureVerificationError(f"JSONL record {number} has invalid sequence")
            if type(venue_timestamp_us) is not int or venue_timestamp_us <= 0:
                raise CaptureVerificationError(f"JSONL record {number} has invalid venue timestamp")
            action = raw.get("action", "update")
            if not isinstance(action, str) or action not in {"snapshot", "update"}:
                raise CaptureVerificationError(f"JSONL record {number} has invalid order-book action")
            if type(record.get("tracker_accepted")) is not bool:
                raise CaptureVerificationError(f"JSONL record {number} lacks tracker_accepted boolean")
            counts = symbol_counts.setdefault(symbol, {"frames": 0, "accepted": 0, "rejected": 0})
            counts["frames"] += 1
            if record["tracker_accepted"]:
                _validate_accepted_book_levels(raw, number)
                previous_sequence = accepted_sequences.get(symbol)
                if action == "snapshot":
                    highest_sequence = highest_accepted_sequences.get(symbol)
                    if highest_sequence is not None and sequence < highest_sequence:
                        raise CaptureVerificationError(f"JSONL record {number} has accepted snapshot sequence regression across connection epochs")
                    accepted_sequences[symbol] = sequence
                    highest_accepted_sequences[symbol] = sequence
                    epoch_key = str(connection_epoch)
                    epoch_snapshots = accepted_snapshots_by_epoch.setdefault(epoch_key, {})
                    epoch_snapshots[symbol] = epoch_snapshots.get(symbol, 0) + 1
                else:
                    if previous_sequence is None:
                        raise CaptureVerificationError(f"JSONL record {number} has accepted update before an accepted snapshot")
                    if sequence != previous_sequence + 1:
                        raise CaptureVerificationError(f"JSONL record {number} has accepted sequence gap, duplicate, or regression")
                    accepted_sequences[symbol] = sequence
                    highest_accepted_sequences[symbol] = sequence
                counts["accepted"] += 1
            else:
                rejected_persisted += 1
                counts["rejected"] += 1
            frame_count += 1
        _assert_file_unchanged(stream, initial_raw_identity, "Raw capture")
        _assert_path_names_open_file(raw_path, stream, "Raw capture", directory_fd)
    actual_hash = digest.hexdigest()
    if actual_hash != expected_hash:
        raise CaptureVerificationError("Raw capture SHA-256 does not match summary")

    expected_size = summary.get("total_bytes_written")
    if type(expected_size) is not int or expected_size < 0 or expected_size != byte_count:
        raise CaptureVerificationError("Raw capture byte count does not match summary")

    expected_frames = summary.get("total_raw_frames")
    if type(expected_frames) is not int or expected_frames < 0 or expected_frames != frame_count:
        raise CaptureVerificationError("Raw frame count does not match summary")
    expected_epochs = summary.get("connection_epoch_count")
    if type(expected_epochs) is not int or expected_epochs < 1:
        raise CaptureVerificationError("Connection epoch count is missing or invalid")
    if connection_epochs_seen and min(connection_epochs_seen) != 0:
        raise CaptureVerificationError("Raw capture connection epochs must begin at zero")
    if connection_epochs_seen and max(connection_epochs_seen) >= expected_epochs:
        raise CaptureVerificationError("Raw capture connection epoch exceeds summary connection count")
    # Epoch IDs count successful transport connections, including connections
    # that closed before yielding a persistable frame. Gaps are therefore valid;
    # ordering and the summary's upper bound are the independently verifiable facts.
    reported_snapshots = summary.get("accepted_snapshots_by_epoch")
    if not isinstance(reported_snapshots, dict):
        raise CaptureVerificationError("accepted_snapshots_by_epoch is missing or invalid")
    normalized_reported_snapshots: dict[str, dict[str, int]] = {}
    for epoch_key, per_symbol in reported_snapshots.items():
        if not isinstance(epoch_key, str) or not epoch_key.isdigit() or str(int(epoch_key)) != epoch_key:
            raise CaptureVerificationError("accepted_snapshots_by_epoch contains an invalid epoch key")
        if not isinstance(per_symbol, dict) or not per_symbol:
            raise CaptureVerificationError("accepted_snapshots_by_epoch contains an invalid symbol map")
        if any(
            not isinstance(symbol, str)
            or type(count) is not int
            or count <= 0
            for symbol, count in per_symbol.items()
        ):
            raise CaptureVerificationError("accepted_snapshots_by_epoch contains invalid snapshot counts")
        normalized_reported_snapshots[epoch_key] = per_symbol
    if normalized_reported_snapshots != accepted_snapshots_by_epoch:
        raise CaptureVerificationError("Accepted snapshot evidence does not match raw capture by epoch and symbol")

    configured_symbols = summary.get("configured_symbols")
    if (
        not isinstance(configured_symbols, list)
        or not configured_symbols
        or any(
            not isinstance(symbol, str)
            or not symbol
            or symbol != symbol.strip()
            or symbol != symbol.upper()
            for symbol in configured_symbols
        )
        or len(set(configured_symbols)) != len(configured_symbols)
    ):
        raise CaptureVerificationError("configured_symbols must be a non-empty unique normalized symbol list")
    configured_symbol_set = set(configured_symbols)
    if not set(symbol_counts).issubset(configured_symbol_set):
        unexpected = sorted(set(symbol_counts) - configured_symbol_set)
        raise CaptureVerificationError(f"Raw capture contains unconfigured symbols: {unexpected}")

    rejected_count = summary.get("rejected_frames_count")
    if type(rejected_count) is not int or rejected_count < rejected_persisted:
        raise CaptureVerificationError("Persisted rejected frames exceed summary rejected count")

    symbol_quality = summary.get("symbol_quality")
    if not isinstance(symbol_quality, dict):
        raise CaptureVerificationError("symbol_quality must be a per-symbol metrics map")
    if set(symbol_quality) != configured_symbol_set:
        raise CaptureVerificationError("symbol_quality inventory must exactly match configured_symbols")
    for symbol, counts in symbol_counts.items():
        metrics = symbol_quality.get(symbol)
        if not isinstance(metrics, dict):
            raise CaptureVerificationError(f"Raw symbol {symbol} is missing from symbol_quality")
        if type(metrics.get("total_messages")) is not int or metrics["total_messages"] != counts["frames"]:
            raise CaptureVerificationError(f"Per-symbol total_messages mismatch for {symbol}")
        if type(metrics.get("valid_updates")) is not int or metrics["valid_updates"] != counts["accepted"]:
            raise CaptureVerificationError(f"Per-symbol valid_updates mismatch for {symbol}")
        if type(metrics.get("rejected_count")) is not int or metrics["rejected_count"] != counts["rejected"]:
            raise CaptureVerificationError(f"Per-symbol rejected_count mismatch for {symbol}")
    for symbol, metrics in symbol_quality.items():
        if not isinstance(symbol, str) or not isinstance(metrics, dict):
            raise CaptureVerificationError("symbol_quality contains an invalid entry")
        if symbol not in symbol_counts and any(
            type(metrics.get(key)) is not int or metrics[key] != 0
            for key in ("total_messages", "valid_updates", "rejected_count")
        ):
            raise CaptureVerificationError(f"Per-symbol metrics claim unobserved frames for {symbol}")

    checks = summary.get("continuity_checks")
    if not isinstance(checks, dict) or not checks or any(type(value) is not bool for value in checks.values()):
        raise CaptureVerificationError("continuity_checks must be a non-empty boolean map")

    # Summary counters and their derived continuity flags are separate claims.
    # Verify both representations agree so a tampered counter cannot hide behind
    # a stale/forged boolean map (or vice versa).
    counter_checks = {
        "reconnect_count": "zero_transport_reconnects",
        "malformed_frames_count": "zero_malformed_frames",
        "rejected_frames_count": "zero_rejected_frames",
        "unexpected_frames_count": "zero_unexpected_frames",
        "persistence_errors_count": "zero_persistence_errors",
        "freshness_violations_count": "zero_symbol_freshness_violations",
    }
    for counter_name, check_name in counter_checks.items():
        counter = summary.get(counter_name)
        if type(counter) is not int or counter < 0:
            raise CaptureVerificationError(f"{counter_name} is missing or invalid")
        if checks.get(check_name) is not (counter == 0):
            raise CaptureVerificationError(f"{counter_name} conflicts with continuity_checks.{check_name}")

    persistence_complete = summary.get("raw_capture_persistence_complete")
    if type(persistence_complete) is not bool:
        raise CaptureVerificationError("raw_capture_persistence_complete is missing or invalid")
    if checks.get("raw_capture_persistence_complete") is not persistence_complete:
        raise CaptureVerificationError("raw_capture_persistence_complete conflicts with continuity_checks")
    freshness_by_symbol = summary.get("freshness_violations_by_symbol")
    if not isinstance(freshness_by_symbol, dict) or any(
        not isinstance(symbol, str)
        or symbol not in configured_symbol_set
        or type(count) is not int
        or count < 0
        for symbol, count in freshness_by_symbol.items()
    ):
        raise CaptureVerificationError("freshness_violations_by_symbol is missing or invalid")
    if sum(freshness_by_symbol.values()) != summary["freshness_violations_count"]:
        raise CaptureVerificationError("Per-symbol freshness counters do not sum to freshness_violations_count")
    verdict = summary.get("continuity_evidence_verdict")
    if not isinstance(verdict, str) or verdict not in {"PARTIAL", "VERIFIED_24H"}:
        raise CaptureVerificationError("Unknown continuity evidence verdict")
    duration = summary.get("duration_seconds")
    if type(duration) not in (int, float) or not math.isfinite(duration) or duration < 0:
        raise CaptureVerificationError("duration_seconds is missing or invalid")
    if verdict == "VERIFIED_24H" and (
        not all(checks.values())
        or rejected_persisted
        or rejected_count != 0
        or checks.get("minimum_24h_duration") is not True
        or duration < 86400.0
    ):
        raise CaptureVerificationError("VERIFIED_24H conflicts with failed checks, rejected frames, or short duration")

    return {
        "integrity_valid": True,
        "evidence_verdict": verdict,
        "evidence_eligible": verdict == "VERIFIED_24H",
        "raw_capture_file": raw_name,
        "raw_capture_sha256": actual_hash,
        "raw_capture_bytes": byte_count,
        "raw_capture_frames": frame_count,
        "persisted_tracker_rejections": rejected_persisted,
        "symbols_verified": len(symbol_counts),
        "per_symbol_frame_counts": {symbol: counts["frames"] for symbol, counts in sorted(symbol_counts.items())},
    }


def verify_capture(summary_path: Path) -> dict[str, Any]:
    """Verify both artifacts relative to one stable directory descriptor when supported."""
    summary_path = Path(summary_path)
    if os.open in getattr(os, "supports_dir_fd", set()) and hasattr(os, "O_DIRECTORY"):
        directory_flags = os.O_RDONLY | os.O_DIRECTORY | getattr(os, "O_NOFOLLOW", 0)
        try:
            directory_fd = os.open(summary_path.parent, directory_flags)
        except (OSError, NotImplementedError, TypeError) as exc:
            raise CaptureVerificationError(
                "Summary directory secure open is unavailable or unsafe"
            ) from exc
        try:
            try:
                directory_metadata = os.fstat(directory_fd)
            except (OSError, NotImplementedError, TypeError) as exc:
                raise CaptureVerificationError(
                    "Summary directory descriptor could not be inspected"
                ) from exc
            if not stat.S_ISDIR(directory_metadata.st_mode):
                raise CaptureVerificationError("Summary parent is not a directory")
            _assert_path_names_open_directory(summary_path.parent, directory_fd)
            result = _verify_capture_in_directory(summary_path, directory_fd)
            _assert_path_names_open_directory(summary_path.parent, directory_fd)
            return result
        finally:
            _close_descriptor(directory_fd, "Summary directory")
    return _verify_capture_in_directory(summary_path, None)


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify a QuantEngine L2 capture summary and raw JSONL artifact")
    parser.add_argument("--summary", required=True, type=Path, help="Path to the capture summary JSON")
    args = parser.parse_args()
    try:
        result = verify_capture(args.summary)
    except (CaptureVerificationError, OSError) as exc:
        print(json.dumps({"integrity_valid": False, "error": str(exc)}, sort_keys=True))
        return 2
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
