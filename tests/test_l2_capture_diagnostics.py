"""Tests for bounded L2 capture transport/freshness event diagnostics."""
from datetime import datetime, timezone, timedelta
import unittest

from core.research.l2_capture_diagnostics import CaptureEventRecorder


class TestCaptureEventRecorder(unittest.TestCase):
    def setUp(self):
        self.tick = 100
        self.now = datetime(2026, 12, 2, tzinfo=timezone.utc)

        def mono():
            self.tick += 1
            return self.tick

        def utc():
            value = self.now
            self.now += timedelta(seconds=1)
            return value

        self.recorder = CaptureEventRecorder(monotonic_ns=mono, utc_now=utc)

    def test_records_disconnect_reconnect_and_freshness_transitions(self):
        self.recorder.transport_disconnected(connection_epoch=0, reason="ConnectionClosed")
        self.recorder.transport_connected(connection_epoch=1)
        self.recorder.freshness_stale(connection_epoch=1, symbol="BTCUSD")
        self.recorder.freshness_stale(connection_epoch=1, symbol="BTCUSD")
        self.recorder.freshness_recovered(connection_epoch=1, symbol="BTCUSD")
        summary = self.recorder.summary_dict()

        self.assertEqual(
            [event["event_type"] for event in summary["events"]],
            [
                "transport_disconnected",
                "transport_connected",
                "symbol_stale_started",
                "symbol_stale_recovered",
            ],
        )
        self.assertEqual(summary["event_count"], 4)
        self.assertTrue(summary["complete"])
        self.assertEqual(
            [event["receipt_mono_ns"] for event in summary["events"]],
            sorted(event["receipt_mono_ns"] for event in summary["events"]),
        )
        self.assertTrue(all(event["timestamp_utc"].endswith("+00:00") for event in summary["events"]))

    def test_stale_episode_is_not_duplicated_until_recovery(self):
        self.recorder.freshness_stale(connection_epoch=0, symbol="ETHUSD")
        self.recorder.freshness_stale(connection_epoch=0, symbol="ETHUSD")
        self.assertEqual(self.recorder.summary_dict()["event_count"], 1)
        self.recorder.freshness_recovered(connection_epoch=0, symbol="ETHUSD")
        self.recorder.freshness_stale(connection_epoch=0, symbol="ETHUSD")
        self.assertEqual(self.recorder.summary_dict()["event_count"], 3)

    def test_event_limit_fails_closed_and_reports_dropped_events(self):
        recorder = CaptureEventRecorder(max_events=1)
        self.assertTrue(recorder.transport_connected(connection_epoch=0))
        self.assertFalse(recorder.transport_disconnected(connection_epoch=0, reason="closed"))
        summary = recorder.summary_dict()
        self.assertFalse(summary["complete"])
        self.assertEqual(summary["event_count"], 1)
        self.assertEqual(summary["dropped_events"], 1)

    def test_invalid_clock_or_epoch_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "connection_epoch"):
            self.recorder.transport_connected(connection_epoch=-1)
        recorder = CaptureEventRecorder(utc_now=lambda: datetime(2026, 12, 2))
        with self.assertRaisesRegex(ValueError, "timezone-aware"):
            recorder.transport_connected(connection_epoch=0)


if __name__ == "__main__":
    unittest.main()
