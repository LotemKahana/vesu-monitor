"""Decimal normalization and APR computation (earn and multiply) per Vesu glossary."""

from typing import TypedDict

from config import ValidatedConfig
from exceptions import AprError

# API rate shape: { value: str, decimals: int }
RateValueDict = dict[str, str | int]

# Position / pool from API (nested dicts).
PositionLike = dict[str, object]
PoolLike = dict[str, object]


class AprThresholdResult(TypedDict):
    """Result of position_apr_and_threshold."""
    position_id: object
    pool_name: str
    type: str
    collateral_symbol: str
    debt_symbol: str | None
    apr_percent: float
    min_apr_percent: float
    below_threshold: bool


def normalize_value(obj: RateValueDict | None) -> float:
    """Convert API { value, decimals } to float. Raises AprError if shape is invalid."""
    if obj is None:
        raise AprError("Rate value object is None")
    if not isinstance(obj, dict):
        raise AprError(f"Rate value must be a dict, got {type(obj).__name__}")
    if "value" not in obj:
        raise AprError("Rate value dict missing 'value' key")
    try:
        val = int(obj["value"])
    except (TypeError, ValueError) as e:
        raise AprError(f"Rate value 'value' must be an integer string: {obj.get('value')!r}") from e
    dec = 18
    if "decimals" in obj and obj["decimals"] is not None:
        try:
            dec = int(obj["decimals"])
        except (TypeError, ValueError) as e:
            raise AprError(f"Rate value 'decimals' must be an integer: {obj.get('decimals')!r}") from e
    return val / (10**dec)


def rate_to_percent(rate_decimal: float) -> float:
    """Convert rate in decimal (0-1) to percentage (e.g. 0.05 -> 5.0)."""
    return rate_decimal * 100.0


def resolve_min_apr_for_position(
    position: PositionLike,
    config: ValidatedConfig,
) -> float:
    """Resolve min_apr_percent for this position from config (first matching rule or default)."""
    if "default_min_apr_percent" not in config:
        raise AprError("Config missing 'default_min_apr_percent'")
    default = config["default_min_apr_percent"]
    if "position_thresholds" not in config:
        raise AprError("Config missing 'position_thresholds'")
    thresholds = config["position_thresholds"]
    pool = position.get("pool") or {}
    pool_id = (pool.get("id") or "").strip()
    pool_name = (pool.get("name") or "").strip()
    collateral = position.get("collateral") or {}
    collateral_symbol = (collateral.get("symbol") or "").strip()
    position_id = (position.get("id") or "").strip()

    for rule in thresholds:
        if not isinstance(rule, dict):
            raise AprError(f"position_thresholds entry must be a dict, got {type(rule).__name__}")
        min_apr = rule.get("min_apr_percent")
        if min_apr is None:
            continue
        if rule.get("position_id") and rule.get("position_id") == position_id:
            return float(min_apr)
        if rule.get("pool_id") and rule.get("pool_id") == pool_id:
            return float(min_apr)
        if (rule.get("pool_name") == pool_name and
                rule.get("collateral_symbol") == collateral_symbol):
            return float(min_apr)
    return float(default)


def earn_apr_percent(position: PositionLike, pool: PoolLike | None) -> float:
    """
    Position APR for earn = supply (lending) APR of the collateral market.
    Raises AprError if pool is missing, collateral/asset not found, or supplyApy missing.
    """
    if not pool:
        raise AprError("Pool is required for earn APR")
    collateral = position.get("collateral")
    if not isinstance(collateral, dict):
        raise AprError("Position missing or invalid 'collateral'")
    collateral_addr = (collateral.get("address") or "").strip()
    if not collateral_addr:
        raise AprError("Position collateral missing 'address'")
    assets = pool.get("assets")
    if not isinstance(assets, list):
        raise AprError("Pool missing or invalid 'assets' list")
    for asset in assets:
        if not isinstance(asset, dict):
            raise AprError("Pool asset entry must be a dict")
        if (asset.get("address") or "").strip() == collateral_addr:
            stats = asset.get("stats")
            if not isinstance(stats, dict):
                raise AprError("Pool asset missing or invalid 'stats'")
            supply_apy = stats.get("supplyApy")
            if supply_apy is None:
                raise AprError("Pool asset stats missing 'supplyApy'")
            rate = normalize_value(supply_apy)
            return rate_to_percent(rate)
    raise AprError(f"Pool has no asset with address {collateral_addr[:18]}...")


def _resolve_asset_apr(client, collateral_symbol: str, stats_c: dict) -> float:
    """
    Resolve collateral LST APR: from chain for xSTRK / xWBTC/xLBTC/xSBTC/xTBTC, else from pool lstApr or 0.
    Returns APR in decimal (0-1). client is a FullNodeClient.
    """
    if client is not None and collateral_symbol:
        try:
            from onchain import get_lst_apr_decimal
            return get_lst_apr_decimal(client, collateral_symbol)
        except ImportError:
            pass
    if stats_c.get("lstApr") is not None:
        return normalize_value(stats_c.get("lstApr"))
    return 0.0


def multiply_apr_percent(position: PositionLike, pool: PoolLike | None, config: ValidatedConfig, client) -> float:
    """
    Net APR for multiply. Raises AprError if pool/position data invalid or required stats missing.
    """
    if not pool:
        raise AprError("Pool is required for multiply APR")
    ltv_obj = position.get("ltv")
    if not isinstance(ltv_obj, dict):
        raise AprError("Position missing or invalid 'ltv'")
    if "current" not in ltv_obj:
        raise AprError("Position ltv missing 'current'")
    ltv_current = normalize_value(ltv_obj.get("current"))
    if ltv_current >= 1.0 or ltv_current < 0:
        raise AprError(f"Position LTV current must be in [0, 1), got {ltv_current}")
    multiplier = 1.0 / (1.0 - ltv_current)
    if multiplier > 100.0:
        multiplier = 100.0

    collateral = position.get("collateral")
    debt = position.get("debt")
    if not isinstance(collateral, dict):
        raise AprError("Position missing or invalid 'collateral'")
    if not isinstance(debt, dict):
        raise AprError("Position missing or invalid 'debt'")
    collateral_addr = (collateral.get("address") or "").strip()
    debt_addr = (debt.get("address") or "").strip()
    if not collateral_addr:
        raise AprError("Position collateral missing 'address'")
    if not debt_addr:
        raise AprError("Position debt missing 'address'")
    assets = pool.get("assets")
    if not isinstance(assets, list):
        raise AprError("Pool missing or invalid 'assets' list")
    collateral_asset = None
    debt_asset = None
    for asset in assets:
        if not isinstance(asset, dict):
            raise AprError("Pool asset entry must be a dict")
        addr = (asset.get("address") or "").strip()
        if addr == collateral_addr:
            collateral_asset = asset
        if addr == debt_addr:
            debt_asset = asset
    if not collateral_asset:
        raise AprError(f"Pool has no asset with collateral address {collateral_addr[:18]}...")
    if not debt_asset:
        raise AprError(f"Pool has no asset with debt address {debt_addr[:18]}...")

    stats_c = collateral_asset.get("stats")
    stats_d = debt_asset.get("stats")
    if not isinstance(stats_c, dict):
        raise AprError("Collateral asset missing or invalid 'stats'")
    if not isinstance(stats_d, dict):
        raise AprError("Debt asset missing or invalid 'stats'")
    if "supplyApy" not in stats_c:
        raise AprError("Collateral asset stats missing 'supplyApy'")
    if "borrowApr" not in stats_d:
        raise AprError("Debt asset stats missing 'borrowApr'")
    lending_apr = normalize_value(stats_c.get("supplyApy"))
    borrow_apr = normalize_value(stats_d.get("borrowApr"))

    # Asset (LST) APR: from chain for xSTRK / staked BTC, else from pool lstApr or 0
    collateral_symbol = (collateral.get("symbol") or "").strip()
    asset_apr = _resolve_asset_apr(client, collateral_symbol, stats_c)
    rewards_apr = 0.0

    # net_apr = multiplier * (asset_apr + lending_apr + rewards_apr) - (multiplier - 1) * borrow_apr
    net_apr = (
        multiplier * (asset_apr + lending_apr + rewards_apr)
        - (multiplier - 1.0) * borrow_apr
    )
    return rate_to_percent(net_apr)


def position_apr_and_threshold(
    position: PositionLike,
    pool: PoolLike | None,
    config: ValidatedConfig,
    client,
) -> AprThresholdResult:
    """
    Compute APR and resolved threshold for one position.
    Raises AprError if position type is unknown or APR cannot be computed.
    """
    ptype_raw = position.get("type")
    if ptype_raw is None or not isinstance(ptype_raw, str):
        raise AprError("Position missing or invalid 'type'")
    ptype = ptype_raw.strip().lower()
    pool_obj = position.get("pool")
    pool_name = (pool_obj.get("name") or "").strip() if isinstance(pool_obj, dict) else ""
    collateral = position.get("collateral")
    collateral_symbol = (collateral.get("symbol") or "").strip() if isinstance(collateral, dict) else ""
    debt = position.get("debt")
    debt_symbol = (debt.get("symbol") or "").strip() if isinstance(debt, dict) else ""

    if ptype == "earn":
        apr = earn_apr_percent(position, pool)
    elif ptype == "multiply":
        apr = multiply_apr_percent(position, pool, config, client)
    else:
        raise AprError(f"Position type must be 'earn' or 'multiply', got {ptype!r}")

    min_apr = resolve_min_apr_for_position(position, config)
    below = apr < min_apr

    return {
        "position_id": position.get("id"),
        "pool_name": pool_name,
        "type": ptype,
        "collateral_symbol": collateral_symbol,
        "debt_symbol": debt_symbol if ptype == "multiply" else None,
        "apr_percent": round(apr, 4),
        "min_apr_percent": min_apr,
        "below_threshold": below,
    }
