"""Bounded, timestamped diagnostics for read-only L2 capture sessions.

This recorder is deliberately separate from evidence verdict logic: events explain
transport/freshness incidents but never make a capture more eligible for PASS.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Callable


class CaptureEventRecorder:
    """Record transport and per-symbol freshness transitions without silent loss."""

    SCHEMA_VERSION = 1

    def __init__(
        self,
        *,
        max_events: int = 100_000,
        monotonic_ns: Callable[[], int] | None = None,
        utc_now: Callable[[], datetime] | None = None,
    ) -> None:
        if type(max_events) is not int or max_events < 1:
            raise ValueError("max_events must be a positive integer")
        import time

        self.max_events = max_events
        self._monotonic_ns = monotonic_ns or time.monotonic_ns
        self._utc_now = utc_now or (lambda: datetime.now(timezone.utc))
        self.events: list[dict[str, Any]] = []
        self.complete = True
        self.dropped_events = 0
        self._stale_symbols: set[str] = set()

    def _record(
        self,
        event_type: str,
        *,
        connection_epoch: int,
        symbol: str | None = None,
        reason: str | None = None,
    ) -> bool:
        if type(connection_epoch) is not int or connection_epoch < 0:
            raise ValueError("connection_epoch must be a non-negative integer")
        if symbol is not None and (not isinstance(symbol, str) or not symbol.strip()):
            raise ValueError("symbol must be a non-empty string")
        if reason is not None and not isinstance(reason, str):
            raise ValueError("reason must be a string")
        if len(self.events) >= self.max_events:
            self.complete = False
            self.dropped_events += 1
            return False
        timestamp = self._utc_now()
        if not isinstance(timestamp, datetime) or timestamp.tzinfo is None:
            raise ValueError("utc_now must return a timezone-aware datetime")
        self.events.append({
            "event_index": len(self.events),
            "event_type": event_type,
            "timestamp_utc": timestamp.astimezone(timezone.utc).isoformat(),
            "receipt_mono_ns": self._monotonic_ns(),
            "connection_epoch": connection_epoch,
            "symbol": symbol,
            "reason": reason,
        })
        return True

    def transport_disconnected(self, *, connection_epoch: int, reason: str) -> bool:
        return self._record(
            "transport_disconnected", connection_epoch=connection_epoch, reason=reason
        )

    def transport_connected(self, *, connection_epoch: int) -> bool:
        return self._record("transport_connected", connection_epoch=connection_epoch)

    def freshness_stale(
        self, *, connection_epoch: int, symbol: str, reason: str = "stale_threshold_exceeded"
    ) -> bool:
        if symbol in self._stale_symbols:
            return True
        recorded = self._record(
            "symbol_stale_started",
            connection_epoch=connection_epoch,
            symbol=symbol,
            reason=reason,
        )
        if recorded:
            self._stale_symbols.add(symbol)
        return recorded

    def freshness_recovered(self, *, connection_epoch: int, symbol: str) -> bool:
        if symbol not in self._stale_symbols:
            return True
        recorded = self._record(
            "symbol_stale_recovered",
            connection_epoch=connection_epoch,
            symbol=symbol,
        )
        if recorded:
            self._stale_symbols.remove(symbol)
        return recorded

    def summary_dict(self) -> dict[str, Any]:
        """Return a detached, schema-versioned diagnostic summary."""
        return {
            "schema_version": self.SCHEMA_VERSION,
            "complete": self.complete,
            "event_count": len(self.events),
            "dropped_events": self.dropped_events,
            "events": [dict(event) for event in self.events],
        }
