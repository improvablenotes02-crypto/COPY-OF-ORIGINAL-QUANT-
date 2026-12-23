"""Phase 329: malformed persisted JSON is normalized to a fail-closed domain error."""
import pytest

from core.accounts.account_risk import (
    AccountRiskError, AccountRiskProfile, AccountRiskScope, AccountRiskState,
)
from core.accounts.persistent_account_risk import SQLiteAccountRiskRepository


def _scope():
    return AccountRiskScope(
        tenant_id="tenant-phase329", account_id="account-phase329",
        provider_account_id="99829", region="INDIA", environment="SANDBOX",
    )


def _profile():
    return AccountRiskProfile(
        risk_per_trade_fraction=0.01, max_order_notional=1000.0,
        max_leverage=2.0, max_daily_loss_fraction=0.05,
        max_weekly_loss_fraction=0.10, max_monthly_loss_fraction=0.20,
        max_total_exposure_fraction=1.5, max_open_positions=10,
        max_pending_orders=5,
    )


@pytest.mark.parametrize("column", ["scope_json", "profile_json", "state_json"])
def test_malformed_account_record_json_raises_account_risk_error(tmp_path, column):
    repository = SQLiteAccountRiskRepository(str(tmp_path / f"{column}.sqlite"))
    scope = _scope()
    try:
        repository.register(
            scope=scope, profile=_profile(),
            initial_state=AccountRiskState(
                scope=scope, risk_basis=10000.0, equity=10000.0, revision=0,
            ),
        )
        repository._connection.execute(
            f"UPDATE account_risk_state SET {column} = ? WHERE tenant_id = ? AND account_id = ?",
            ("{malformed", scope.tenant_id, scope.account_id),
        )
        with pytest.raises(AccountRiskError, match="persisted"):
            repository.get(scope)
    finally:
        repository.close()


def test_malformed_settlement_evidence_json_raises_account_risk_error(tmp_path):
    repository = SQLiteAccountRiskRepository(str(tmp_path / "evidence.sqlite"))
    scope = _scope()
    reservation_id = "QE-phase329-corrupt-evidence"
    try:
        repository.register(
            scope=scope, profile=_profile(),
            initial_state=AccountRiskState(
                scope=scope, risk_basis=10000.0, equity=10000.0, revision=0,
            ),
        )
        repository._connection.execute(
            "INSERT INTO account_risk_reservations "
            "(reservation_id, tenant_id, account_id, proposal_json, notional, status, created_revision) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (reservation_id, scope.tenant_id, scope.account_id, "{}", 10.0, "SETTLED", 1),
        )
        repository._connection.execute(
            "INSERT INTO account_risk_reservation_evidence "
            "(reservation_id, tenant_id, account_id, evidence_json) VALUES (?, ?, ?, ?)",
            (reservation_id, scope.tenant_id, scope.account_id, "not-json"),
        )
        with pytest.raises(AccountRiskError, match="reconciliation evidence"):
            repository.get_reservation_evidence(scope=scope, reservation_id=reservation_id)
    finally:
        repository.close()
