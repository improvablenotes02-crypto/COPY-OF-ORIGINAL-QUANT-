"""Regression tests for the paper preview's fail-closed launcher boundary."""

import contextlib
import io
import os
from unittest.mock import patch

from scripts import paper_preview


class _Engine:
    runtimes = {}
    routed = 0
    unrouted = 0
    route_errors = 0


def test_launcher_requires_verified_contracts_and_never_logs_token():
    secret = "preview-test-secret-must-not-appear"
    output = io.StringIO()
    with patch.dict(os.environ, {
        "PAPER_MODE": "true",
        "LIVE_MODE": "0",
        "EXECUTION_MODE": "PAPER",
        "CONTROL_API_TOKEN": secret,
        "CONTROL_API_PORT": "8787",
        "PREVIEW_SYMBOLS": "BTCUSDT",
        "PREVIEW_TIMEFRAME": "1m",
        "PREVIEW_RUN_SECONDS": "1",
    }, clear=False), \
         patch("core.runtime.paper_main.ExplicitSymbolUniverseManager") as manager, \
         patch("core.runtime.paper_main.build_paper_engine",
               return_value=(_Engine(), object())), \
         patch("data.delta.rest_candle_transport.RestPollingCandleTransport"), \
         patch("core.monitoring.preview_routes.preview_routes",
               return_value={}), \
         patch("core.monitoring.service.run_paper_with_monitoring"):
        with contextlib.redirect_stdout(output):
            assert paper_preview.main() == 0

    manager.assert_called_once_with(
        symbols=["BTCUSDT"], timeframe="1m", strict_contracts=True
    )
    assert secret not in output.getvalue()
    assert "bearer token configured (value not logged)" in output.getvalue()
