# Phase 307 — Historical Release-Lineage Forensic Audit

**Date:** 2026-12-23  
**Disposition:** Historical evidence incomplete; release posture remains HOLD.

## Runtime identity drift
Phase 165 pins runtime infrastructure to `d5f9546e0b30b498556b4d0eb58d048e75e9c0a31785bf202ae37f7a599ad3da`. The current successor checkout computes `707fcd7e38d9f3372dda4b241692222c3fdb5f5283e30d1dfc2e5b280abb284c`. The strategy-core identity remains `7cef0d21631b57e15a4c07e41cf6aec8400c4048dd350ed862caf22992fa7d9e`. Runtime files changed in the later Phase 293–306 history. The available Git history begins at the Phase 238 successor import (`c196a98`), so the original Phase 165 runtime snapshot cannot be independently reconstructed here. Historical assertions must not be silently rewritten.

## Phase 170 record
The Phase 171–175 tests expect SHA-256 `418bb9b5e30b580ea4138d1d2cc4b678a6c465f4ea644aa70941a82d9029d6d8` for `reports/PHASE170_RECONCILIATION_RESULTS.json`; the current committed file hashes to `09a36651fb01fdf3a8484ad97c2d240e607fab45e0fd9084331d70174ecaa703`. Its available history points only to the successor import. The discrepancy is unclassified: there is insufficient evidence to call it corruption or to change either digest.

## Phase 171 evidence
The gate references `research/results/phase171_maker_execution_research.json`, which is absent. Its runner requires `research/captures/phase167_recon/l2/delta_ob_updates_archive.json`, also absent. The Markdown narrative is not a substitute for machine-readable evidence. The runner was not executed and no synthetic data was created.

## Disposition
Preserve historical records and pins. Restore the authoritative Phase 165/170 snapshots and Phase 167 L2 capture before attempting reconciliation. Keep missing queue-dynamics evidence unavailable, and retain release HOLD. No live order-writing or production promotion is authorized.

## Reproduction
```bash
python - <<'PY'
from pathlib import Path
from core.research.strategy_identity import get_versioned_identities
x = get_versioned_identities(Path('.'))
print(x['strategy_core']['sha256'])
print(x['runtime_infrastructure']['sha256'])
PY
sha256sum reports/PHASE170_RECONCILIATION_RESULTS.json
test -f research/results/phase171_maker_execution_research.json
test -f research/captures/phase167_recon/l2/delta_ob_updates_archive.json
```
