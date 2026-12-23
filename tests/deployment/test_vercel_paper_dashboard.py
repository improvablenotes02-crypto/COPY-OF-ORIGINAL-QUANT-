import json
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[2]


class VercelPaperDashboardTests(unittest.TestCase):
    def test_vercel_uses_static_output_not_main_py_python_detection(self):
        config = json.loads((ROOT / "vercel.json").read_text())
        self.assertIsNone(config["framework"])
        self.assertEqual(config["outputDirectory"], "public")

    def test_dashboard_has_accessible_navigation_and_keyboard_focus(self):
        page = (ROOT / "public" / "index.html").read_text()
        for marker in (
            'class="skip" href="#content"',
            '<header class="top"',
            '<nav class="nav" aria-label="Dashboard sections"',
            'aria-live="polite"',
            'aria-labelledby="safeguards-title"',
            '<footer class="foot"',
            ':focus-visible',
            'prefers-reduced-motion:reduce',
            '</footer>',
        ):
            self.assertIn(marker, page)

    def test_operational_readiness_is_explicitly_static_and_fail_closed(self):
        page = (ROOT / "public" / "index.html").read_text()
        for marker in (
            'href="#readiness"',
            'id="readiness"',
            'aria-labelledby="readiness-title"',
            'class="checks"',
            'scope="col"',
            "Static deployment checks only",
            "not a live health probe",
            "Monitoring gateway",
            "Disconnected",
            "Market data",
            "Unavailable",
            "Order execution",
            "Disabled",
        ):
            self.assertIn(marker, page)

    def test_data_policy_never_presents_unverified_or_stale_values(self):
        page = (ROOT / "public" / "index.html").read_text()
        for marker in (
            'href="#data-policy"',
            'id="data-policy"',
            'aria-labelledby="data-policy-title"',
            'class="policy-grid"',
            "Source state",
            "Not configured",
            "Last successful snapshot",
            "None received",
            "Freshness",
            "Unknown",
            "Suppress values; never label cached data as current",
            'role="region" aria-label="Operational readiness table" tabindex="0"',
            "min-width:620px",
        ):
            self.assertIn(marker, page)

    def test_static_dashboard_is_explicitly_read_only_and_fail_closed(self):
        page = (ROOT / "public" / "index.html").read_text()
        for marker in (
            "PAPER / RESEARCH ONLY",
            "Not connected",
            "PAPER ONLY",
            "LIVE_MODE",
            "LIVE_EXECUTE",
            "ALLOW_LIVE",
            "does not invent account balances",
            "No order-entry controls",
        ):
            self.assertIn(marker, page)
        self.assertNotIn('type="password"', page.lower())
        self.assertNotIn("exchange-api-key", page.lower())


if __name__ == "__main__":
    unittest.main()
