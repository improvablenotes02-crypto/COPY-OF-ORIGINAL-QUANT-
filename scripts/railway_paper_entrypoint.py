"""Railway process entrypoint with a hard PAPER-only execution boundary.

Railway must never inherit a LIVE setting from a stale service variable.
This wrapper establishes the execution mode before importing ``main`` or
any module that snapshots configuration at import time.
"""
from __future__ import annotations

import os
import runpy


# Railway is a paper-runtime host only. Override every execution selector,
# including the explicit mode override, so a misconfigured/stale variable
# cannot arm exchange order writing through this service.
_PAPER_ONLY_ENV = {
    "EXECUTION_MODE": "PAPER",
    "PAPER_MODE": "true",
    "LIVE_MODE": "false",
    "LIVE_EXECUTE": "false",
    "ALLOW_LIVE": "false",
}
for _name, _value in _PAPER_ONLY_ENV.items():
    os.environ[_name] = _value

print(
    "RAILWAY_EXECUTION_BOUNDARY mode=PAPER live_mode=false "
    "live_execute=false allow_live=false",
    flush=True,
)

# Preserve normal Python process signals and Railway shutdown semantics.
runpy.run_module("main", run_name="__main__")
