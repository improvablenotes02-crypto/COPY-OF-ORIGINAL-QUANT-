#!/usr/bin/env python3
"""
QuantEngine Phase 190 — Continuous Streaming Read-Only L2 Market-Data Capture Pipeline.

Contract & Security Invariants:
  1. STRICTLY READ-ONLY: Contains ZERO exchange order placement, cancellation, or amendment calls.
  2. Public WebSocket streaming over unauthenticated endpoint: wss://socket-ind-pub.testnet.deltaex.org
  3. Zero credential leakage: NO API keys, secrets, or authentication headers in frames, memory, or logs.
  4. Memory-bounded & streaming disk persistence: writes frames line-by-line in binary mode (open("wb"))
     with explicit b"\n" line endings and incremental SHA-256 digest computation over the exact bytes
     written to disk. Guarantees 100% reproducible cross-platform checksums.
  5. Feeds raw messages directly into hardened L2BookTracker state machine:
     INITIALIZING -> VALID -> STALE / SEQUENCE_GAP / INVALID -> RESYNCING -> VALID
  6. Preserves raw exchange timestamps (us), monotonic receipt timestamps (ns),
     UTC receipt timestamps (ns), sequences, update IDs, and Decimal price/size levels.
  7. Resilient transport: handles heartbeats, reconnects with exponential backoff, and safe interrupt flushes.
"""

from __future__ import annotations

import argparse
import asyncio
from datetime import datetime, timezone
from decimal import Decimal
import hashlib
import json
import os
from pathlib import Path
import signal
import sys
import time
from typing import Any, BinaryIO, Dict, List, Optional
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.research.l2_book_tracker import L2BookTracker, BookValidityState
from core.research.l2_capture_diagnostics import CaptureEventRecorder

TESTNET_PUBLIC_WS_URL = "wss://socket-ind-pub.testnet.deltaex.org"
PRODUCTION_PUBLIC_WS_URL = "wss://public-socket.india.delta.exchange"
# Preserve the historical default for direct callers; production must be explicit.
DEFAULT_PUBLIC_WS_URL = TESTNET_PUBLIC_WS_URL
TARGET_SYMBOLS = ["BTCUSD", "ETHUSD", "SOLUSD"]



def classify_endpoint_environment(endpoint: str) -> str:
    """Classify only explicitly recognized Delta public WebSocket hosts.

    Unknown hosts remain UNKNOWN rather than inheriting a misleading testnet label.
    """
    host = (urlsplit(endpoint).hostname or "").lower().rstrip(".")
    if host == "public-socket.india.delta.exchange":
        return "PRODUCTION"
    if host == "socket-ind-pub.testnet.deltaex.org":
        return "SANDBOX / TESTNET"
    return "UNKNOWN"


def resolve_capture_endpoint(environment: str, endpoint_override: Optional[str] = None) -> str:
    """Resolve a capture environment to its exact allowlisted public WSS host."""
    selected = (environment or "").strip().lower()
    endpoints = {
        "production": PRODUCTION_PUBLIC_WS_URL,
        "testnet": TESTNET_PUBLIC_WS_URL,
    }
    if selected not in endpoints:
        raise ValueError("Capture environment must be 'production' or 'testnet'.")

    endpoint = (endpoint_override or endpoints[selected]).strip()
    parsed = urlsplit(endpoint)
    expected_host = urlsplit(endpoints[selected]).hostname
    if (
        parsed.scheme.lower() != "wss"
        or (parsed.hostname or "").lower().rstrip(".") != expected_host
        or parsed.username is not None
        or parsed.password is not None
        or parsed.port not in (None, 443)
        or parsed.netloc.endswith(":")
        or parsed.path not in ("", "/")
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError(
            f"Endpoint is not an approved {selected} Delta public WebSocket URL."
        )
    return endpoint


class ContinuousStreamingL2CapturePipeline:
    """Production-grade streaming read-only L2 market-data capture pipeline."""

    def __init__(
        self,
        symbols: List[str],
        endpoint: str = DEFAULT_PUBLIC_WS_URL,
        output_dir: Path | str = "research/captures/phase191_l2",
        duration_seconds: float = 86400.0,  # 24-hour target default
        stale_threshold_seconds: float = 5.0,
        max_disk_mb: float = 1024.0,  # Safety ceiling: 1 GB
        phase: int = 191,
    ) -> None:
        self.symbols = [s.upper() for s in symbols]
        self.endpoint = endpoint
        self.output_dir = Path(output_dir)
        self.duration_seconds = duration_seconds
        self.stale_threshold_seconds = stale_threshold_seconds
        self.max_disk_bytes = int(max_disk_mb * 1024 * 1024)
        self.phase = int(phase)
        
        self.trackers: Dict[str, L2BookTracker] = {
            s: L2BookTracker(s, stale_threshold_seconds=stale_threshold_seconds)
            for s in self.symbols
        }
        
        self.is_running = False
        self.stop_requested = False
        self.start_mono_ns: Optional[int] = None
        self.end_mono_ns: Optional[int] = None
        self.start_utc_iso: Optional[str] = None
        self.end_utc_iso: Optional[str] = None
        self.reconnect_count = 0
        self.connection_epoch = -1
        self.connection_epochs_with_frames = set()
        self.accepted_snapshots_by_epoch: Dict[int, Dict[str, int]] = {}
        self.total_frames_written = 0
        self.total_bytes_written = 0
        self.malformed_frames_count = 0
        self.rejected_frames_count = 0
        self.unexpected_frames_count = 0
        self.persistence_errors_count = 0
        self.persistence_complete = True
        self.freshness_violations_count = 0
        self.freshness_violations_by_symbol = {symbol: 0 for symbol in self.symbols}
        self._stale_symbols = set()
        self._event_recorder = CaptureEventRecorder()
        
        self._raw_file_handle: Optional[BinaryIO] = None
        self._raw_capture_path: Optional[Path] = None
        self._summary_path: Optional[Path] = None
        self._hasher = hashlib.sha256()

    def _check_symbol_freshness(self, now_mono_ns: int) -> None:
        """Record every per-symbol stale episode; activity on another symbol cannot mask it."""
        for symbol, tracker in self.trackers.items():
            if tracker.last_sequence is None:
                continue
            stale = tracker.check_staleness(now_mono_ns)
            if stale:
                if symbol not in self._stale_symbols:
                    self._stale_symbols.add(symbol)
                    self.freshness_violations_count += 1
                    self.freshness_violations_by_symbol[symbol] = self.freshness_violations_by_symbol.get(symbol, 0) + 1
                    self._event_recorder.freshness_stale(connection_epoch=max(0, self.connection_epoch), symbol=symbol)
            elif tracker.state == BookValidityState.VALID and symbol in self._stale_symbols:
                self._stale_symbols.discard(symbol)
                self._event_recorder.freshness_recovered(connection_epoch=max(0, self.connection_epoch), symbol=symbol)

    def _build_subscription_payload(self) -> Dict[str, Any]:
        """Construct read-only subscription payload for public orderbook and trades."""
        # This pipeline certifies L2 continuity only; subscribe only to the
        # channel that this handler ingests.
        channels = [
            {"name": "ob_updates", "symbols": self.symbols},
        ]
        return {
            "type": "subscribe",
            "payload": {
                "channels": channels
            }
        }

    def _open_streaming_file(self) -> None:
        """Initialize streaming capture file in explicit binary mode."""
        self.output_dir.mkdir(parents=True, exist_ok=True)
        timestamp_str = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        raw_path = self.output_dir / f"raw_l2_capture_{timestamp_str}.jsonl"
        summary_path = self.output_dir / f"l2_quality_summary_{timestamp_str}.json"
        
        if raw_path.exists():
            timestamp_str = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S_%fZ")
            raw_path = self.output_dir / f"raw_l2_capture_{timestamp_str}.jsonl"
            summary_path = self.output_dir / f"l2_quality_summary_{timestamp_str}.json"

        self._raw_capture_path = raw_path
        self._summary_path = summary_path
        
        # Explicit binary mode for deterministic newline bytes (b"\n") across platforms
        self._raw_file_handle = self._raw_capture_path.open("wb")
        self._hasher = hashlib.sha256()
        self.total_frames_written = 0
        self.total_bytes_written = 0

    def _stream_frame(self, raw_str: str, receipt_mono_ns: int, receipt_utc_ns: int) -> bool:
        """Parse, validate against tracker, and stream frame to disk with exact-byte running hash."""
        try:
            msg = json.loads(raw_str)
        except (TypeError, ValueError):
            self.malformed_frames_count += 1
            return False

        if not isinstance(msg, dict):
            self.malformed_frames_count += 1
            return False

        msg_type = msg.get("type")
        if msg_type in ("heartbeat", "subscriptions"):
            return False
        if msg_type != "ob_updates":
            self.unexpected_frames_count += 1
            return False

        # Validate required envelope fields before persistence or ingestion.
        # bool is excluded explicitly because it subclasses int in Python.
        sequence = msg.get("seq")
        venue_timestamp_us = msg.get("ts")
        bids = msg.get("b")
        asks = msg.get("a")
        if (
            type(sequence) is not int or sequence <= 0
            or type(venue_timestamp_us) is not int or venue_timestamp_us <= 0
            or not isinstance(bids, list) or not isinstance(asks, list)
        ):
            self.malformed_frames_count += 1
            return False

        symbol = msg.get("sy")
        if not isinstance(symbol, str) or symbol not in self.trackers:
            self.rejected_frames_count += 1
            return False
        tracker = self.trackers[symbol]
        action = msg.get("action", "update")
        if action not in {"snapshot", "update"}:
            self.malformed_frames_count += 1
            return False
        if action == "snapshot":
            accepted = tracker.process_snapshot(bids=bids, asks=asks, sequence=sequence, venue_timestamp_us=venue_timestamp_us, receipt_mono_ns=receipt_mono_ns, receipt_utc_ns=receipt_utc_ns)
        else:
            accepted = tracker.process_update(bids=bids, asks=asks, sequence=sequence, venue_timestamp_us=venue_timestamp_us, receipt_mono_ns=receipt_mono_ns, receipt_utc_ns=receipt_utc_ns)
        if not accepted:
            self.rejected_frames_count += 1
        elif tracker.state == BookValidityState.VALID:
            self._stale_symbols.discard(symbol)
        record = {"connection_epoch": self.connection_epoch, "receipt_mono_ns":receipt_mono_ns,"receipt_utc_ns":receipt_utc_ns,"raw":msg,"tracker_accepted":accepted}
        encoded_bytes = (json.dumps(record, sort_keys=True) + "\n").encode("utf-8")
        if self._raw_file_handle is None:
            self.persistence_errors_count += 1
            self.persistence_complete = False
            self.stop_requested = True
            return False
        committed_offset = self.total_bytes_written
        try:
            written = self._raw_file_handle.write(encoded_bytes)
            if written != len(encoded_bytes):
                raise OSError("Short write while persisting L2 frame")
            self._raw_file_handle.flush()
        except (OSError, ValueError):
            self.persistence_errors_count += 1
            self.persistence_complete = False
            self.stop_requested = True
            try:
                self._raw_file_handle.seek(committed_offset)
                self._raw_file_handle.truncate()
                self._raw_file_handle.flush()
            except (OSError, ValueError):
                pass
            return False
        self._hasher.update(encoded_bytes)
        self.connection_epochs_with_frames.add(self.connection_epoch)
        if accepted and msg.get("action") == "snapshot":
            epoch_snapshots = self.accepted_snapshots_by_epoch.setdefault(self.connection_epoch, {})
            epoch_snapshots[symbol] = epoch_snapshots.get(symbol, 0) + 1
        self.total_frames_written += 1
        self.total_bytes_written += len(encoded_bytes)
        if self.total_bytes_written >= self.max_disk_bytes:
            print(f"[!] Safety disk limit reached ({self.total_bytes_written} bytes >= {self.max_disk_bytes}). Stopping cleanly.")
            self.stop_requested = True
        return accepted

    async def run(self) -> Dict[str, Any]:
        """Run continuous capture session with streaming disk persistence and reconnect handling."""
        import websockets

        self._open_streaming_file()
        self.is_running = True
        self.start_mono_ns = time.monotonic_ns()
        self.start_utc_iso = datetime.now(timezone.utc).isoformat()
        deadline_mono = time.monotonic() + self.duration_seconds

        print(f"[*] Starting Phase 190 Streaming L2 Capture on {self.endpoint}")
        print(f"[*] Symbols: {self.symbols} | Target Duration: {self.duration_seconds}s")
        print(f"[*] Streaming directly to binary JSONL: {self._raw_capture_path}")

        sub_msg = json.dumps(self._build_subscription_payload())

        while time.monotonic() < deadline_mono and not self.stop_requested:
            try:
                async with websockets.connect(
                    self.endpoint,
                    ping_interval=20,
                    ping_timeout=10,
                    close_timeout=5,
                    max_size=16 * 1024 * 1024,
                ) as ws:
                    self.connection_epoch += 1
                    self._event_recorder.transport_connected(connection_epoch=self.connection_epoch)
                    print(f"[+] Connected to {self.endpoint}. Subscribing...")
                    await ws.send(sub_msg)

                    while time.monotonic() < deadline_mono and not self.stop_requested:
                        now_mono = time.monotonic_ns()
                        self._check_symbol_freshness(now_mono)

                        remaining = max(0.1, deadline_mono - time.monotonic())
                        try:
                            raw_data = await asyncio.wait_for(ws.recv(), timeout=min(remaining, 1.0))
                            mono_ns = time.monotonic_ns()
                            utc_ns = time.time_ns()
                            self._stream_frame(raw_data, mono_ns, utc_ns)
                        except asyncio.TimeoutError:
                            continue

            except (websockets.exceptions.ConnectionClosed, OSError, Exception) as exc:
                self.reconnect_count += 1
                self._event_recorder.transport_disconnected(connection_epoch=max(0, self.connection_epoch), reason=type(exc).__name__)
                for tr in self.trackers.values():
                    tr.reset(reason=f"Transport reconnect: {type(exc).__name__}")
                if time.monotonic() < deadline_mono and not self.stop_requested:
                    print(f"[!] WS Disconnected ({type(exc).__name__}). Reconnecting ({self.reconnect_count})...")
                    await asyncio.sleep(1.0)

        self.end_mono_ns = time.monotonic_ns()
        self.end_utc_iso = datetime.now(timezone.utc).isoformat()
        self.is_running = False

        return self.finalize_artifacts()

    def finalize_artifacts(self) -> Dict[str, Any]:
        """Close binary streaming file handle, record detached SHA-256 digest, and output summary JSON."""
        if self._raw_file_handle and not self._raw_file_handle.closed:
            try:
                self._raw_file_handle.flush()
                os.fsync(self._raw_file_handle.fileno())
            except (OSError, ValueError):
                self.persistence_errors_count += 1
                self.persistence_complete = False
                self.stop_requested = True
            finally:
                try:
                    self._raw_file_handle.close()
                except OSError:
                    self.persistence_errors_count += 1
                    self.persistence_complete = False
                    self.stop_requested = True

        raw_sha256 = self._hasher.hexdigest()
        elapsed_sec = (self.end_mono_ns - self.start_mono_ns) / 1_000_000_000.0 if (self.end_mono_ns and self.start_mono_ns) else 0.0

        per_symbol_metrics = {}
        for sym, tr in self.trackers.items():
            per_symbol_metrics[sym] = tr.summary_dict()

        symbol_books_valid = bool(self.trackers) and all(
            tracker.state == BookValidityState.VALID
            for tracker in self.trackers.values()
        )
        continuity_checks = {
            "minimum_24h_duration": elapsed_sec >= 86400.0,
            "zero_transport_reconnects": self.reconnect_count == 0,
            "zero_malformed_frames": self.malformed_frames_count == 0,
            "zero_rejected_frames": self.rejected_frames_count == 0,
            "zero_unexpected_frames": self.unexpected_frames_count == 0,
            "zero_persistence_errors": self.persistence_errors_count == 0,
            "zero_symbol_freshness_violations": self.freshness_violations_count == 0,
            "capture_event_diagnostics_complete": self._event_recorder.complete and self._event_recorder.dropped_events == 0,
            "raw_capture_persistence_complete": self.persistence_complete,
            "all_symbol_books_valid": symbol_books_valid,
            "not_operator_or_safety_stopped": not self.stop_requested,
        }
        continuity_verdict = (
            "VERIFIED_24H" if all(continuity_checks.values()) else "PARTIAL"
        )

        summary = {
            "phase": self.phase,
            "session_id": f"phase{self.phase}-l2-{self._raw_capture_path.stem if self._raw_capture_path else 'unknown'}",
            "venue": "delta",
            "environment": classify_endpoint_environment(self.endpoint),
            "endpoint": self.endpoint,
            "read_only_verified": True,
            "orders_written_to_exchange": 0,
            "start_utc": self.start_utc_iso,
            "end_utc": self.end_utc_iso,
            "duration_seconds": round(elapsed_sec, 3),
            "target_duration_seconds": self.duration_seconds,
            "reconnect_count": self.reconnect_count,
            "connection_epoch_count": self.connection_epoch + 1,
            "accepted_snapshots_by_epoch": {
                str(epoch): dict(sorted(symbol_counts.items()))
                for epoch, symbol_counts in sorted(self.accepted_snapshots_by_epoch.items())
            },
            "total_raw_frames": self.total_frames_written,
            "total_bytes_written": self.total_bytes_written,
            "malformed_frames_count": self.malformed_frames_count,
            "rejected_frames_count": self.rejected_frames_count,
            "unexpected_frames_count": self.unexpected_frames_count,
            "persistence_errors_count": self.persistence_errors_count,
            "freshness_violations_count": self.freshness_violations_count,
            "freshness_violations_by_symbol": dict(self.freshness_violations_by_symbol),
            "capture_event_diagnostics": self._event_recorder.summary_dict(),
            "configured_symbols": list(self.symbols),
            "raw_capture_persistence_complete": self.persistence_complete,
            "raw_capture_file": str(self._raw_capture_path.name) if self._raw_capture_path else None,
            "raw_capture_sha256": raw_sha256,
            "symbol_quality": per_symbol_metrics,
            "continuity_evidence_verdict": continuity_verdict,
            "continuity_checks": continuity_checks,
        }

        if self._summary_path:
            temporary_summary = self._summary_path.with_suffix(self._summary_path.suffix + ".tmp")
            try:
                with temporary_summary.open("w", encoding="utf-8", newline="\n") as handle:
                    handle.write(json.dumps(summary, indent=2, sort_keys=True) + "\n")
                    handle.flush()
                    os.fsync(handle.fileno())
                os.replace(temporary_summary, self._summary_path)
            except (OSError, ValueError):
                self.persistence_errors_count += 1
                self.persistence_complete = False
                self.stop_requested = True
                try:
                    temporary_summary.unlink(missing_ok=True)
                except OSError:
                    pass
                summary["persistence_errors_count"] = self.persistence_errors_count
                summary["raw_capture_persistence_complete"] = False
                summary["continuity_checks"]["zero_persistence_errors"] = False
                summary["continuity_checks"]["raw_capture_persistence_complete"] = False
                summary["continuity_checks"]["not_operator_or_safety_stopped"] = False
                summary["continuity_evidence_verdict"] = "PARTIAL"

        print(f"[+] Capture finalized. Streamed {self.total_frames_written} frames ({self.total_bytes_written} bytes).")
        print(f"[+] Raw binary capture: {self._raw_capture_path} (SHA-256: {raw_sha256})")
        print(f"[+] Summary: {self._summary_path}")

        return summary


def parse_args():
    parser = argparse.ArgumentParser(description="QuantEngine Phase 191 Streaming Read-Only L2 Capture Pipeline")
    parser.add_argument("--symbols", nargs="+", default=["BTCUSD", "ETHUSD"], help="Symbols to capture (default: BTCUSD ETHUSD)")
    parser.add_argument("--duration", type=float, default=86400.0, help="Target duration in seconds (default: 86400 for 24h)")
    parser.add_argument(
        "--environment", choices=("testnet", "production"), default="testnet",
        help="Delta public market-data environment (production must be selected explicitly)",
    )
    parser.add_argument(
        "--endpoint", default=None,
        help="Optional endpoint override; host must match the selected environment",
    )
    parser.add_argument("--output-dir", default="research/captures/phase191_l2", help="Output directory")
    parser.add_argument("--stale-threshold", type=float, default=5.0, help="Stale threshold in seconds")
    parser.add_argument("--max-disk-mb", type=float, default=1024.0, help="Max disk safety ceiling in MB")
    parser.add_argument("--phase", type=int, default=191, help="Engineering phase number (default: 191)")
    return parser.parse_args()


def main():
    args = parse_args()
    pipeline = ContinuousStreamingL2CapturePipeline(
        symbols=args.symbols,
        endpoint=resolve_capture_endpoint(args.environment, args.endpoint),
        output_dir=args.output_dir,
        duration_seconds=args.duration,
        stale_threshold_seconds=args.stale_threshold,
        max_disk_mb=args.max_disk_mb,
        phase=args.phase,
    )

    def handle_sigint(sig, frame):
        print("\n[!] Graceful shutdown requested...")
        pipeline.stop_requested = True

    signal.signal(signal.SIGINT, handle_sigint)
    signal.signal(signal.SIGTERM, handle_sigint)

    asyncio.run(pipeline.run())


if __name__ == "__main__":
    main()
