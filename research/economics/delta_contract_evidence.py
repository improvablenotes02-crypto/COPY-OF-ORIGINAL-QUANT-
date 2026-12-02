"""Hash-bound, fail-closed observations of Delta public product metadata."""
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
import hashlib, json
from pathlib import Path
from typing import Any, Mapping

SCHEMA_VERSION = "1"
ENDPOINT = "/v2/products/{symbol}"

def _canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()

def _decimal(value, name, positive=False):
    try: number = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError) as exc: raise ValueError(f"{name} missing or nonnumeric") from exc
    if not number.is_finite() or (number <= 0 if positive else number < 0): raise ValueError(f"{name} outside accepted range")
    return str(number)

def _timestamp(value):
    try: parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (ValueError, AttributeError) as exc: raise ValueError("captured_at must be ISO-8601") from exc
    if parsed.tzinfo is None: raise ValueError("captured_at must include timezone")
    return parsed.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")

def _asset(product, name):
    asset = product.get(name)
    if not isinstance(asset, Mapping) or not isinstance(asset.get("symbol"), str) or not asset["symbol"].strip():
        raise ValueError(f"{name}.symbol missing")
    return {"id": asset.get("id"), "symbol": asset["symbol"], "precision": asset.get("precision")}

@dataclass(frozen=True)
class DeltaContractObservation:
    region: str
    symbol: str
    product_id: int
    captured_at: str
    product: Mapping[str, Any]
    evidence_sha256: str
    provenance_status: str = "REAL"
    def to_dict(self):
        return {"schema_version": SCHEMA_VERSION, "venue": "DELTA", "region": self.region,
                "symbol": self.symbol, "product_id": self.product_id,
                "source_endpoint": ENDPOINT.format(symbol=self.symbol), "captured_at": self.captured_at,
                "provenance_status": self.provenance_status, "product": dict(self.product),
                "evidence_sha256": self.evidence_sha256,
                "executable_spec_status": "BLOCKED_INCOMPLETE_CONTRACT_RULES",
                "unavailable_fields": ["quantity_step", "minimum_order_size", "maximum_order_size",
                                       "verified_contract_kind", "verified_contract_multiplier"]}

def _fingerprint(payload):
    return hashlib.sha256(_canonical(payload)).hexdigest()

def build_observation(*, response, symbol, region, captured_at):
    if region != "INDIA": raise ValueError("only INDIA region supported")
    if not isinstance(response, Mapping) or response.get("success") is not True:
        raise ValueError("Delta response unsuccessful")
    p = response.get("result")
    if not isinstance(p, Mapping) or p.get("symbol") != symbol: raise ValueError("requested product mismatch")
    if p.get("contract_type") != "perpetual_futures": raise ValueError("not perpetual futures")
    if p.get("state") != "live" or p.get("trading_status") != "operational":
        raise ValueError("product not live and operational")
    pid = p.get("id")
    if isinstance(pid, bool) or not isinstance(pid, int) or pid <= 0: raise ValueError("invalid product id")
    cv = _decimal(p.get("contract_value"), "contract_value", True)
    tick = _decimal(p.get("tick_size"), "tick_size", True)
    maker = _decimal(p.get("maker_commission_rate"), "maker_commission_rate")
    taker = _decimal(p.get("taker_commission_rate"), "taker_commission_rate")
    if Decimal(maker) > 1 or Decimal(taker) > 1: raise ValueError("commission rate exceeds 100%")
    under, quote, settle = (_asset(p, x) for x in ("underlying_asset", "quoting_asset", "settling_asset"))
    if p.get("contract_unit_currency") != under["symbol"]: raise ValueError("contract unit currency mismatch")
    if p.get("is_quanto") is not False: raise ValueError("quanto classification not explicitly false")
    normalized = {"id": pid, "symbol": symbol, "contract_type": "perpetual_futures", "state": "live",
        "trading_status": "operational", "contract_value_observed": cv, "contract_unit_currency": under["symbol"],
        "tick_size": tick, "maker_commission_rate": maker, "taker_commission_rate": taker,
        "underlying_asset": under, "quoting_asset": quote, "settling_asset": settle,
        "is_quanto": False, "settlement_time": p.get("settlement_time"),
        "quantity_step": None, "minimum_order_size": None, "maximum_order_size": None,
        "verified_contract_kind": None, "verified_contract_multiplier": None}
    ts = _timestamp(captured_at)
    payload = {"region": region, "symbol": symbol, "product_id": pid, "captured_at": ts, "product": normalized}
    return DeltaContractObservation(region, symbol, pid, ts, normalized, _fingerprint(payload))

def write_observation(observation, path):
    Path(path).write_text(json.dumps(observation.to_dict(), indent=2, sort_keys=True) + "\n", encoding="utf-8")

def load_and_verify(path):
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    if raw.get("schema_version") != SCHEMA_VERSION or raw.get("venue") != "DELTA" or raw.get("provenance_status") != "REAL":
        raise ValueError("unsupported or non-real contract evidence")
    if raw.get("source_endpoint") != ENDPOINT.format(symbol=raw.get("symbol")): raise ValueError("endpoint mismatch")
    p = raw.get("product")
    if not isinstance(p, Mapping): raise ValueError("product missing")
    payload = {"region": raw.get("region"), "symbol": raw.get("symbol"), "product_id": raw.get("product_id"),
               "captured_at": raw.get("captured_at"), "product": dict(p)}
    expected = _fingerprint(payload)
    if raw.get("evidence_sha256") != expected: raise ValueError("fingerprint mismatch")
    if raw.get("executable_spec_status") != "BLOCKED_INCOMPLETE_CONTRACT_RULES":
        raise ValueError("cannot promote to executable")
    missing = ("quantity_step", "minimum_order_size", "maximum_order_size",
               "verified_contract_kind", "verified_contract_multiplier")
    if any(p.get(k) is not None for k in missing): raise ValueError("unobserved contract fields cannot be promoted")
    return DeltaContractObservation(str(raw["region"]), str(raw["symbol"]), int(raw["product_id"]),
                                    str(raw["captured_at"]), dict(p), expected)
