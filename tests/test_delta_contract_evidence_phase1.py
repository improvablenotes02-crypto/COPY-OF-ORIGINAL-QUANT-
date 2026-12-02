import json
import pytest
from research.economics.delta_contract_evidence import (
    build_observation, load_and_verify, write_observation, _fingerprint,
)

def product(symbol="BTCUSD", pid=27, tick="0.5", value="0.001"):
    base = symbol.removesuffix("USD")
    return {"success": True, "result": {
        "id": pid, "symbol": symbol, "contract_type": "perpetual_futures",
        "state": "live", "trading_status": "operational", "contract_value": value,
        "contract_unit_currency": base, "tick_size": tick,
        "maker_commission_rate": "0.0002", "taker_commission_rate": "0.0005",
        "underlying_asset": {"id": 1, "symbol": base, "precision": 8},
        "quoting_asset": {"id": 2, "symbol": "USD", "precision": 8},
        "settling_asset": {"id": 2, "symbol": "USD", "precision": 8},
        "is_quanto": False, "settlement_time": None,
    }}

def test_observation_roundtrip_preserves_missing_rules(tmp_path):
    item = build_observation(response=product(), symbol="BTCUSD", region="INDIA",
                             captured_at="2026-12-02T10:00:00+05:30")
    assert item.product["quantity_step"] is None
    assert item.to_dict()["executable_spec_status"] == "BLOCKED_INCOMPLETE_CONTRACT_RULES"
    path = tmp_path / "contract.json"
    write_observation(item, path)
    assert load_and_verify(path).evidence_sha256 == item.evidence_sha256

def test_wrong_region_symbol_type_and_status_rejected():
    with pytest.raises(ValueError, match="INDIA"):
        build_observation(response=product(), symbol="BTCUSD", region="GLOBAL", captured_at="2026-12-02T10:00:00Z")
    with pytest.raises(ValueError, match="mismatch"):
        build_observation(response=product(), symbol="ETHUSD", region="INDIA", captured_at="2026-12-02T10:00:00Z")
    raw = product(); raw["result"]["contract_type"] = "spot"
    with pytest.raises(ValueError, match="perpetual"):
        build_observation(response=raw, symbol="BTCUSD", region="INDIA", captured_at="2026-12-02T10:00:00Z")
    raw = product(); raw["result"]["trading_status"] = "suspended"
    with pytest.raises(ValueError, match="live and operational"):
        build_observation(response=raw, symbol="BTCUSD", region="INDIA", captured_at="2026-12-02T10:00:00Z")

def test_missing_tick_or_invalid_asset_rejected():
    raw = product(); raw["result"].pop("tick_size")
    with pytest.raises(ValueError, match="tick_size"):
        build_observation(response=raw, symbol="BTCUSD", region="INDIA", captured_at="2026-12-02T10:00:00Z")
    raw = product(); raw["result"]["underlying_asset"]["symbol"] = "ETH"
    with pytest.raises(ValueError, match="currency mismatch"):
        build_observation(response=raw, symbol="BTCUSD", region="INDIA", captured_at="2026-12-02T10:00:00Z")

def test_tampering_and_contract_field_promotion_rejected(tmp_path):
    item = build_observation(response=product(), symbol="BTCUSD", region="INDIA",
                             captured_at="2026-12-02T10:00:00Z")
    path = tmp_path / "contract.json"; write_observation(item, path)
    raw = json.loads(path.read_text()); raw["product"]["tick_size"] = "0.1"
    path.write_text(json.dumps(raw))
    with pytest.raises(ValueError, match="fingerprint mismatch"): load_and_verify(path)
    raw["product"]["tick_size"] = "0.5"; raw["product"]["quantity_step"] = "0.001"
    payload = {"region": raw["region"], "symbol": raw["symbol"], "product_id": raw["product_id"],
               "captured_at": raw["captured_at"], "product": raw["product"]}
    raw["evidence_sha256"] = _fingerprint(payload); path.write_text(json.dumps(raw))
    with pytest.raises(ValueError, match="cannot be promoted"): load_and_verify(path)
