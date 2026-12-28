"""Dashboard transport-safety regression tests."""
from pathlib import Path
import unittest


class DashboardTransportSafetyTests(unittest.TestCase):
    def test_monitoring_fetch_rejects_redirects(self):
        source = (Path(__file__).resolve().parents[1] / "public" / "index.html").read_text(encoding="utf-8")
        self.assertIn('credentials:"omit",redirect:"error"', source)


if __name__ == "__main__":
    unittest.main()
