"""
Starknet RPC client: call pool view functions via starknet-py Contract.
ABIs are minimal entries in abi_constants.py to avoid getClassAt at runtime.
"""

import asyncio
import json
import logging
from collections.abc import Mapping
from typing import TypedDict

from abi_constants import (
    LST_MINTING_CURVE_ABI,
    LST_REWARD_SUPPLIER_ABI,
    LST_STAKING_ABI,
    POOL_ABI,
    PRAGMA_ORACLE_ABI,
)

from starknet_py.contract import Contract
from starknet_py.net.client_models import SierraContractClass
from starknet_py.net.full_node_client import FullNodeClient
from starknet_py.net.models import parse_address
from starknet_py.proxy.contract_abi_resolver import ContractAbiResolver

from exceptions import OnChainError

logger = logging.getLogger(__name__)

# Vesu V2 uses SCALE = 10^18 for rate/utilization (see vesu-v2 src/units.cairo)
SCALE = 10**18

# Seconds per year for APR annualization (glossary: borrow_apr = (1 + interest_rate)**(360*86400) - 1)
SECONDS_PER_YEAR = 360 * 86400

# starknet-py deserializes struct returns as tuple of one mapping; keys are AssetConfig field names.
_AssetConfigMapping = Mapping[str, int | bool]
AssetConfigResult = (
    tuple[_AssetConfigMapping, ...]
    | list[_AssetConfigMapping]
    | object  # fallback: object with .reserve etc.
)

# ABI entry: type, name, inputs, etc. (variable shape)
AbiEntry = dict[str, object]


def _u256_to_int(value: object) -> int:
    """Convert u256 (low, high) tuple or dict to Python int. Plain int passed through."""
    if isinstance(value, int):
        return value
    if isinstance(value, (list, tuple)) and len(value) >= 2:
        low, high = int(value[0]), int(value[1])
        return low + (high << 128)
    if isinstance(value, (list, tuple)) and len(value) == 1:
        return _u256_to_int(value[0])
    if isinstance(value, dict) and "low" in value and "high" in value:
        return int(value["low"]) + (int(value["high"]) << 128)
    return int(value)


class _RateApiValue(TypedDict):
    value: str
    decimals: int


# Position-like dict from Vesu API (pool, collateral, debt, type, id, ltv, ...).
PositionLike = dict[str, object]

# Pool built from chain: id, name, assets (list of { address, symbol, stats }).
PoolFromChain = dict[str, object]


def _get_contract(
    client: FullNodeClient,
    contract_address: str,
    abi: list[AbiEntry] | None = None,
) -> Contract:
    """Build Contract from client and address. If abi is provided, use it (no getClassAt). Else fetch via get_class_at."""
    if abi is not None:
        cairo_version = 1  # Sierra (Cairo 2)
        try:
            return Contract(
                address=contract_address,
                abi=abi,
                provider=client,
                cairo_version=cairo_version,
            )
        except Exception as e:
            raise OnChainError(f"Contract init failed for {contract_address[:18]}...: {e}") from e
    try:
        contract_class = client.get_class_at_sync(
            contract_address=contract_address,
            block_number="latest",
        )
    except Exception as e:
        logger.debug("get_class_at failed for %s: %s", contract_address[:18], e)
        raise OnChainError(f"get_class_at failed for {contract_address[:18]}...: {e}") from e
    if contract_class.abi is None:
        raise OnChainError(f"Contract at {contract_address[:18]}... returned no ABI")
    resolved_abi = ContractAbiResolver.get_abi_from_contract_class(contract_class)
    if isinstance(resolved_abi, str):
        resolved_abi = json.loads(resolved_abi)
    cairo_version = 1 if isinstance(contract_class, SierraContractClass) else 0
    try:
        return Contract(
            address=contract_address,
            abi=resolved_abi,
            provider=client,
            cairo_version=cairo_version,
        )
    except Exception as e:
        raise OnChainError(f"Contract init failed for {contract_address[:18]}...: {e}") from e


async def _get_contract_async(
    client: FullNodeClient,
    contract_address: str,
    abi: list[AbiEntry] | None = None,
) -> Contract:
    """Build Contract (async). If abi is provided, use it (no getClassAt). Else fetch via get_class_at."""
    if abi is not None:
        cairo_version = 1
        try:
            return Contract(
                address=contract_address,
                abi=abi,
                provider=client,
                cairo_version=cairo_version,
            )
        except Exception as e:
            raise OnChainError(f"Contract init failed for {contract_address[:18]}...: {e}") from e
    try:
        contract_class = await client.get_class_at(
            contract_address=contract_address,
            block_number="latest",
        )
    except Exception as e:
        logger.debug("get_class_at failed for %s: %s", contract_address[:18], e)
        raise OnChainError(f"get_class_at failed for {contract_address[:18]}...: {e}") from e
    if contract_class.abi is None:
        raise OnChainError(f"Contract at {contract_address[:18]}... returned no ABI")
    resolved_abi = ContractAbiResolver.get_abi_from_contract_class(contract_class)
    if isinstance(resolved_abi, str):
        resolved_abi = json.loads(resolved_abi)
    cairo_version = 1 if isinstance(contract_class, SierraContractClass) else 0
    try:
        return Contract(
            address=contract_address,
            abi=resolved_abi,
            provider=client,
            cairo_version=cairo_version,
        )
    except Exception as e:
        raise OnChainError(f"Contract init failed for {contract_address[:18]}...: {e}") from e


def _get_pool_contract(client: FullNodeClient, pool_address: str) -> Contract:
    """Return pool Contract. Uses hardcoded POOL_ABI when non-empty, else getClassAt."""
    return _get_contract(client, pool_address, abi=POOL_ABI if POOL_ABI else None)


async def _get_pool_contract_async(client: FullNodeClient, pool_address: str) -> Contract:
    """Async: return pool Contract. Uses hardcoded POOL_ABI when non-empty, else getClassAt."""
    return await _get_contract_async(client, pool_address, abi=POOL_ABI if POOL_ABI else None)


def fetch_pool_abi(client: FullNodeClient, pool_address: str) -> list[AbiEntry]:
    """Fetch pool contract ABI using starknet-py (getClassAt). Raises OnChainError on failure."""
    contract = _get_pool_contract(client, pool_address)
    return contract.data.abi


# Vesu V2 IPool view names (pool.cairo IPool trait). Do not guess; see vesu-v2 repo and docs.
POOL_VIEW_ASSET_CONFIG = "asset_config"  # (asset) -> AssetConfig
POOL_VIEW_UTILIZATION = "utilization"     # (asset) -> u256
POOL_VIEW_INTEREST_RATE = "interest_rate" # (asset, utilization, last_updated, last_full_utilization_rate) -> u256

# LST (liquid staking) contracts for asset APR: Endur staking / reward supplier.
# Staking minting curve: yearly_mint
LST_MINTING_CURVE_ADDRESS = "0x00ca1705e74233131dbcdee7f1b8d2926bf262168c7df339004b3f46015b6984"
# Staking contract: get_current_total_staking_power(index) — 0 = STRK, 1 = staked BTC
LST_STAKING_CONTRACT_ADDRESS = "0x00ca1702e64c81d9a07b86bd2c540188d92a2c73cf5cc0e508d949015e7e84a7"
# Reward supplier: get_alpha
LST_REWARD_SUPPLIER_ADDRESS = "0x009035556d1ee136e7722ae4e78f92828553a45eed3bc9b2aba90788ec2ca112"

# xSTRK: Endur takes 15% fee from staking rewards
LST_XSTRK_FEE_FRACTION = 0.15

# Symbols that use STRK staking pool (index 0). xSTRK APR = yearly_mint / (1 - alpha/100) / strk_stake * (1 - fee).
LST_SYMBOLS_STRK = frozenset({"xstrk"})
# Symbols that use staked BTC pool (index 1). APR in STRK then converted to BTC terms via Pragma.
LST_SYMBOLS_BTC = frozenset({"xwbtc", "xlbtc", "xsbtc", "xtbtc"})

# Pragma Oracle (Starknet Mainnet) for STRK/USD and LST conversion rates.
# https://docs.pragma.build/starknet/development and https://docs.pragma.build/starknet/assets
PRAGMA_ORACLE_ADDRESS = "0x2a85bd616f912537c50a49a4076db02c00b29b2cdc8a197ce92ed1837fa875b"
# Spot pair_id = str_to_felt(uppercased "STRK/USD")
PRAGMA_PAIR_STRK_USD = 6004514686061859652
# Conversion rate feeds (use with Median); 8 decimals
PRAGMA_PAIR_CONVERSION_XWBTC_USD = 384270964630611589151504336040458606883082949444
PRAGMA_PAIR_CONVERSION_XLBTC_USD = 384270964630611589151504336039665973348665742148
PRAGMA_PAIR_CONVERSION_XSBTC_USD = 384270964630611589151504336040170376506931237700
PRAGMA_PAIR_CONVERSION_XTBTC_USD = 384270964630611589151504336040242434100969165636
LST_SYMBOL_TO_PRAGMA_CONVERSION_PAIR: dict[str, int] = {
    "xwbtc": PRAGMA_PAIR_CONVERSION_XWBTC_USD,
    "xlbtc": PRAGMA_PAIR_CONVERSION_XLBTC_USD,
    "xsbtc": PRAGMA_PAIR_CONVERSION_XSBTC_USD,
    "xtbtc": PRAGMA_PAIR_CONVERSION_XTBTC_USD,
}


def _get_pragma_spot_price(client: FullNodeClient, pair_id: int) -> tuple[int, int]:
    """
    Fetch spot/conversion price from Pragma oracle. get_data(SpotEntry(pair_id), Median).
    Returns (price, decimals) with price in 10**decimals units. Raises OnChainError on failure.
    """
    oracle = _get_contract(
        client, PRAGMA_ORACLE_ADDRESS, abi=PRAGMA_ORACLE_ABI if PRAGMA_ORACLE_ABI else None
    )
    if "get_data" not in oracle.functions:
        raise OnChainError("Pragma oracle has no get_data view")
    # starknet-py expects enum as dict with variant name: {"VariantName": value}; unit variant as {"Median": None}
    data_type = {"SpotEntry": pair_id}
    aggregation_mode = {"Median": None}
    try:
        result = oracle.functions["get_data"].call_sync(
            data_type, aggregation_mode, block_number="latest"
        )
    except Exception as e:
        raise OnChainError(f"Pragma get_data failed for pair_id {pair_id}: {e}") from e
    # PragmaPricesResponse: price (u128), decimals (u32), ...
    if isinstance(result, (list, tuple)) and len(result) >= 1:
        resp = result[0]
    else:
        resp = result
    if isinstance(resp, dict) or (hasattr(resp, "get") and hasattr(resp, "__getitem__")):
        price = resp.get("price") if hasattr(resp, "get") else getattr(resp, "price", None)
        decimals = resp.get("decimals") if hasattr(resp, "get") else getattr(resp, "decimals", 8)
    else:
        raise OnChainError(f"Pragma get_data returned unexpected shape: {type(resp)}")
    if price is None:
        raise OnChainError("Pragma response missing price")
    return (int(price), int(decimals) if decimals is not None else 8)


def _view_single_felt(contract: Contract, view_name: str, *args: object) -> int:
    """Call a view that returns a single u256/felt; return as int. Raises OnChainError on failure."""
    if view_name not in contract.functions:
        raise OnChainError(f"Contract has no view '{view_name}'")
    try:
        result = contract.functions[view_name].call_sync(*args, block_number="latest")
    except Exception as e:
        raise OnChainError(f"Call {view_name} failed: {e}") from e
    if isinstance(result, (list, tuple)) and len(result) >= 1:
        return int(result[0])
    return int(result)


def _view_staking_powers(contract: Contract) -> dict[int, int]:
    """
    Call get_current_total_staking_power() (0 args). Returns a tuple of two structs:
    (OrderedDict({'amount_18_decimals': ...}), OrderedDict({'amount_18_decimals': ...})) for index 0 (STRK) and 1 (BTC).
    Returns dict mapping index -> amount as int.
    """
    view_name = "get_current_total_staking_power"
    if view_name not in contract.functions:
        raise OnChainError(f"Contract has no view '{view_name}'")
    try:
        result = contract.functions[view_name].call_sync(block_number="latest")
    except Exception as e:
        raise OnChainError(f"Call {view_name} failed: {e}") from e
    if not isinstance(result, (list, tuple)) or len(result) != 1:
        raise OnChainError(
            f"get_current_total_staking_power: expected tuple of 1 element, got {type(result)} len={len(result) if isinstance(result, (list, tuple)) else 'n/a'}"
        )
    result = result[0]
    out: dict[int, int] = {}
    for index in (0, 1):
        entry = result[index]
        amt = None
        if isinstance(entry, dict) or (hasattr(entry, "get") or hasattr(entry, "__getitem__")):
            amt = entry.get("amount_18_decimals") if hasattr(entry, "get") else getattr(entry, "amount_18_decimals", None)
        if amt is None:
            continue
        if isinstance(amt, str):
            out[index] = int(amt, 16) if amt.startswith("0x") else int(amt)
        else:
            out[index] = int(amt)
    return out


def get_lst_apr_decimal(client: FullNodeClient, symbol: str) -> float:
    """
    Compute LST asset APR (decimal 0-1) from staking contracts.
    - xSTRK: yearly_mint / (1 - alpha/100) / strk_stake, then subtract 15% Endur fee.
    - xWBTC/xLBTC/xSBTC/xTBTC: yearly_mint * (alpha/100) / btc_stake.
    get_current_total_staking_power() takes 0 args and returns a struct with "0" (STRK) and "1" (BTC), each amount_18_decimals.
    Returns 0.0 for unsupported symbols. Raises OnChainError if contracts fail for a supported symbol.
    """
    sym = (symbol or "").strip().lower()
    if not sym:
        return 0.0
    if sym not in LST_SYMBOLS_STRK and sym not in LST_SYMBOLS_BTC:
        return 0.0

    curve = _get_contract(
        client, LST_MINTING_CURVE_ADDRESS, abi=LST_MINTING_CURVE_ABI if LST_MINTING_CURVE_ABI else None
    )
    staking = _get_contract(
        client, LST_STAKING_CONTRACT_ADDRESS, abi=LST_STAKING_ABI if LST_STAKING_ABI else None
    )
    reward_supplier = _get_contract(
        client, LST_REWARD_SUPPLIER_ADDRESS, abi=LST_REWARD_SUPPLIER_ABI if LST_REWARD_SUPPLIER_ABI else None
    )

    yearly_mint = _view_single_felt(curve, "yearly_mint")
    alpha = _view_single_felt(reward_supplier, "get_alpha")
    staking_powers = _view_staking_powers(staking)

    if sym in LST_SYMBOLS_STRK:
        # STRK pool index 0
        total_stake = staking_powers.get(0, 0)
        if total_stake == 0:
            return 0.0
        alpha_pct = alpha / 100.0
        denom = 1.0 - alpha_pct
        if denom <= 0:
            return 0.0
        raw_apr = yearly_mint * denom / total_stake
        net_apr = raw_apr * (1.0 - LST_XSTRK_FEE_FRACTION)
        return net_apr
    else:
        # Staked BTC pool index 1. Rewards are in STRK; convert APR to BTC terms via Pragma.
        total_stake = staking_powers.get(1, 0)
        if total_stake == 0:
            return 0.0
        alpha_pct = alpha / 100.0
        net_apr_strk = yearly_mint * alpha_pct / total_stake  # APR in STRK (decimal)
        # Apply same Endur fee as xSTRK, then convert to BTC terms
        net_apr_strk_after_fee = net_apr_strk * (1.0 - LST_XSTRK_FEE_FRACTION)
        # Convert STRK-denominated APR to BTC-denominated: net_apr_btc = net_apr_strk_after_fee * (STRK/USD) / (xBTC/USD)
        strk_price_val, strk_dec = _get_pragma_spot_price(client, PRAGMA_PAIR_STRK_USD)
        lst_pair_id = LST_SYMBOL_TO_PRAGMA_CONVERSION_PAIR.get(sym)
        if lst_pair_id is None:
            return net_apr_strk_after_fee
        lst_price_val, lst_dec = _get_pragma_spot_price(client, lst_pair_id)
        if lst_price_val == 0:
            return 0.0
        strk_per_usd = strk_price_val / (10**strk_dec)
        lst_per_usd = lst_price_val / (10**lst_dec)
        net_apr = net_apr_strk_after_fee * (strk_per_usd / lst_per_usd)
        return net_apr


def _parse_asset_config_result(result: AssetConfigResult | None) -> dict[str, int]:
    """
    Parse AssetConfig return from pool.asset_config(asset).
    starknet-py deserializes struct returns as a tuple of one element: (OrderedDict({...}),)
    with AssetConfig field names as keys. Raises OnChainError if result shape is unexpected.
    """
    if result is None:
        raise OnChainError("asset_config returned None")
    try:
        # starknet-py: view that returns a struct comes back as (struct_dict,) — tuple of one mapping
        if isinstance(result, (list, tuple)) and len(result) == 1:
            d = result[0]
            if isinstance(d, dict) or (hasattr(d, "keys") and hasattr(d, "__getitem__")):
                def _get(key: str, default: int = 0) -> int:
                    v = d.get(key, default) if hasattr(d, "get") else getattr(d, key, default)
                    return _u256_to_int(v) if v else default
                return {
                    "total_nominal_debt": _get("total_nominal_debt", 0),
                    "reserve": _get("reserve", 0),
                    "scale": _get("scale", SCALE) or SCALE,
                    "last_updated": int(d.get("last_updated", 0) or 0) if hasattr(d, "get") else int(getattr(d, "last_updated", 0) or 0),
                    "last_rate_accumulator": _get("last_rate_accumulator", SCALE) or SCALE,
                    "last_full_utilization_rate": _get("last_full_utilization_rate", 0),
                    "fee_rate": _get("fee_rate", 0),
                }
        # Fallback: attribute-style (e.g. named tuple)
        if hasattr(result, "reserve"):
            def _attr(key: str, default: int = 0) -> int:
                v = getattr(result, key, default) or default
                return _u256_to_int(v) if key != "last_updated" else int(v)
            return {
                "total_nominal_debt": _attr("total_nominal_debt", 0),
                "reserve": _attr("reserve", 0),
                "scale": _attr("scale", SCALE) or SCALE,
                "last_updated": int(getattr(result, "last_updated", 0) or 0),
                "last_rate_accumulator": _attr("last_rate_accumulator", SCALE) or SCALE,
                "last_full_utilization_rate": _attr("last_full_utilization_rate", 0),
                "fee_rate": _attr("fee_rate", 0),
            }
    except (TypeError, ValueError) as e:
        raise OnChainError(f"parse_asset_config failed: {e}") from e
    raise OnChainError(
        "asset_config result has unexpected shape: expected tuple of one mapping or object with .reserve"
    )


def _compute_borrow_and_supply_apr(
    contract: Contract,
    asset_addr: str,
    cfg: dict[str, int],
    block_number: int | str = "latest",
) -> tuple[float, float]:
    """
    Compute borrow_apr and supply_apr (decimal 0-1) per Vesu glossary.
    Raises OnChainError on invalid address, missing view, or call failure.
    """
    try:
        addr_int = parse_address(asset_addr)
    except Exception as e:
        raise OnChainError(f"Invalid asset address {asset_addr[:18]}...: {e}") from e
    for key in ("reserve", "total_nominal_debt", "scale", "last_updated", "last_rate_accumulator", "last_full_utilization_rate"):
        if key not in cfg:
            raise OnChainError(f"AssetConfig missing required key: {key}")
    reserve = cfg["reserve"]
    total_nominal_debt = cfg["total_nominal_debt"]
    scale = cfg["scale"] or SCALE
    last_ra = cfg["last_rate_accumulator"] or SCALE
    last_updated = cfg["last_updated"]
    last_full_util = cfg["last_full_utilization_rate"]
    fee_rate_scaled = cfg.get("fee_rate", 0) or 0

    # total_debt (asset scale) = (total_nominal_debt * last_rate_accumulator * scale) / (SCALE * SCALE) per common.cairo
    if last_ra == 0:
        total_debt = 0
    else:
        total_debt = (total_nominal_debt * last_ra * scale) // (SCALE * SCALE)
    total_supplied = reserve + total_debt
    if total_supplied == 0:
        utilization = 0
    else:
        utilization = (total_debt * SCALE) // total_supplied

    # Get current per-second interest rate from pool (Vesu interest_rate view)
    if POOL_VIEW_INTEREST_RATE not in contract.functions:
        raise OnChainError(
            f"Pool ABI has no '{POOL_VIEW_INTEREST_RATE}'; ensure contract is Vesu V2 Pool"
        )
    try:
        ir_result = contract.functions[POOL_VIEW_INTEREST_RATE].call_sync(
            addr_int, utilization, last_updated, last_full_util, block_number=block_number
        )
    except Exception as e:
        raise OnChainError(f"interest_rate call failed for {asset_addr[:18]}...: {e!r}") from e
    if isinstance(ir_result, (list, tuple)) and len(ir_result) >= 1:
        interest_rate_scaled = _u256_to_int(ir_result[0])
    else:
        try:
            interest_rate_scaled = _u256_to_int(ir_result)
        except (TypeError, ValueError) as e:
            raise OnChainError(f"interest_rate returned unexpected value: {ir_result!r}") from e
    rate_per_second = interest_rate_scaled / SCALE

    # borrow_apr (decimal) = (1 + rate_per_second)^SECONDS_PER_YEAR - 1
    borrow_apr = (1.0 + rate_per_second) ** SECONDS_PER_YEAR - 1.0
    util_decimal = utilization / SCALE
    # Net supply APR: lender revenue after protocol fee (fee_rate same scale as SCALE)
    fee_rate_decimal = min(1.0, fee_rate_scaled / SCALE)
    supply_apr = util_decimal * borrow_apr * (1.0 - fee_rate_decimal)
    return (supply_apr, borrow_apr)


async def _compute_borrow_and_supply_apr_async(
    contract: Contract,
    asset_addr: str,
    cfg: dict[str, int],
    block_number: int | str = "latest",
) -> tuple[float, float]:
    """
    Async version: compute borrow_apr and supply_apr (decimal 0-1) per Vesu glossary.
    Raises OnChainError on invalid address, missing view, or call failure.
    """
    try:
        addr_int = parse_address(asset_addr)
    except Exception as e:
        raise OnChainError(f"Invalid asset address {asset_addr[:18]}...: {e}") from e
    for key in ("reserve", "total_nominal_debt", "scale", "last_updated", "last_rate_accumulator", "last_full_utilization_rate"):
        if key not in cfg:
            raise OnChainError(f"AssetConfig missing required key: {key}")
    reserve = cfg["reserve"]
    total_nominal_debt = cfg["total_nominal_debt"]
    scale = cfg["scale"] or SCALE
    last_ra = cfg["last_rate_accumulator"] or SCALE
    last_updated = cfg["last_updated"]
    last_full_util = cfg["last_full_utilization_rate"]
    fee_rate_scaled = cfg.get("fee_rate", 0) or 0

    if last_ra == 0:
        total_debt = 0
    else:
        total_debt = (total_nominal_debt * last_ra * scale) // (SCALE * SCALE)
    total_supplied = reserve + total_debt
    if total_supplied == 0:
        utilization = 0
    else:
        utilization = (total_debt * SCALE) // total_supplied

    if POOL_VIEW_INTEREST_RATE not in contract.functions:
        raise OnChainError(
            f"Pool ABI has no '{POOL_VIEW_INTEREST_RATE}'; ensure contract is Vesu V2 Pool"
        )
    try:
        ir_result = await contract.functions[POOL_VIEW_INTEREST_RATE].call(
            addr_int, utilization, last_updated, last_full_util, block_number=block_number
        )
    except Exception as e:
        raise OnChainError(f"interest_rate call failed for {asset_addr[:18]}...: {e!r}") from e
    if isinstance(ir_result, (list, tuple)) and len(ir_result) >= 1:
        interest_rate_scaled = _u256_to_int(ir_result[0])
    else:
        try:
            interest_rate_scaled = _u256_to_int(ir_result)
        except (TypeError, ValueError) as e:
            raise OnChainError(f"interest_rate returned unexpected value: {ir_result!r}") from e
    rate_per_second = interest_rate_scaled / SCALE

    borrow_apr = (1.0 + rate_per_second) ** SECONDS_PER_YEAR - 1.0
    util_decimal = utilization / SCALE
    fee_rate_decimal = min(1.0, fee_rate_scaled / SCALE)
    supply_apr = util_decimal * borrow_apr * (1.0 - fee_rate_decimal)
    return (supply_apr, borrow_apr)


def get_pool_rates_from_chain(
    client: FullNodeClient,
    pool_address: str,
    asset_addresses: list[str],
) -> dict[str, dict[str, float]]:
    """
    Fetch pool state from chain and compute per-asset supply_apr and borrow_apr (decimal 0-1).
    Raises OnChainError if pool or any asset fails. Returns dict keyed by asset_address.
    """
    contract = _get_pool_contract(client, pool_address)
    if POOL_VIEW_ASSET_CONFIG not in contract.functions:
        raise OnChainError(
            f"Pool ABI has no '{POOL_VIEW_ASSET_CONFIG}'; ensure the contract is Vesu V2 Pool"
        )
    if not asset_addresses:
        raise OnChainError("asset_addresses must not be empty")

    block_number = client.get_block_number_sync()
    out: dict[str, dict[str, float]] = {}
    for asset_addr in asset_addresses:
        try:
            addr_int = parse_address(asset_addr)
        except Exception as e:
            raise OnChainError(f"Invalid asset address {asset_addr[:18]}...: {e}") from e
        try:
            result = contract.functions[POOL_VIEW_ASSET_CONFIG].call_sync(
                addr_int, block_number=block_number
            )
        except Exception as e:
            raise OnChainError(f"asset_config call failed for {asset_addr[:18]}...: {e!r}") from e
        cfg = _parse_asset_config_result(result)
        rates = _compute_borrow_and_supply_apr(contract, asset_addr, cfg, block_number=block_number)
        supply_apr, borrow_apr = rates
        out[asset_addr] = {"supply_apr": supply_apr, "borrow_apr": borrow_apr}
    return out


async def get_pool_rates_from_chain_async(
    client: FullNodeClient,
    pool_address: str,
    asset_addresses: list[str],
) -> dict[str, dict[str, float]]:
    """
    Async: fetch pool state from chain and compute per-asset supply_apr and borrow_apr (decimal 0-1).
    Raises OnChainError if pool or any asset fails. Returns dict keyed by asset_address.
    """
    contract = await _get_pool_contract_async(client, pool_address)
    if POOL_VIEW_ASSET_CONFIG not in contract.functions:
        raise OnChainError(
            f"Pool ABI has no '{POOL_VIEW_ASSET_CONFIG}'; ensure the contract is Vesu V2 Pool"
        )
    if not asset_addresses:
        raise OnChainError("asset_addresses must not be empty")

    block_number = await client.get_block_number()
    out: dict[str, dict[str, float]] = {}
    for asset_addr in asset_addresses:
        try:
            addr_int = parse_address(asset_addr)
        except Exception as e:
            raise OnChainError(f"Invalid asset address {asset_addr[:18]}...: {e}") from e
        try:
            result = await contract.functions[POOL_VIEW_ASSET_CONFIG].call(
                addr_int, block_number=block_number
            )
        except Exception as e:
            raise OnChainError(f"asset_config call failed for {asset_addr[:18]}...: {e!r}") from e
        cfg = _parse_asset_config_result(result)
        supply_apr, borrow_apr = await _compute_borrow_and_supply_apr_async(contract, asset_addr, cfg, block_number=block_number)
        out[asset_addr] = {"supply_apr": supply_apr, "borrow_apr": borrow_apr}
    return out


def get_pool_abi_cached(
    client: FullNodeClient,
    pool_address: str,
    cache: dict[str, list[AbiEntry]],
) -> list[AbiEntry]:
    """Fetch and cache pool ABI. Cache key = pool_address. Raises OnChainError on failure."""
    if pool_address in cache:
        return cache[pool_address]
    abi = fetch_pool_abi(client, pool_address)
    cache[pool_address] = abi
    return abi


def _rate_to_api_value(rate_decimal: float) -> _RateApiValue:
    """Convert rate in 0-1 to API shape { value, decimals }."""
    return {"value": str(int(rate_decimal * 1e18)), "decimals": 18}


async def build_pool_from_chain_async(
    client: FullNodeClient,
    position: PositionLike,
) -> PoolFromChain:
    """
    Async: build a minimal pool dict from on-chain data for this position.
    Expects position.pool.id, position.pool.name, position.collateral.address. Raises OnChainError on failure.
    """
    pool = position.get("pool")
    if not isinstance(pool, dict):
        raise OnChainError("position missing or invalid 'pool'")
    pool_id = (pool.get("id") or "").strip()
    pool_name = (pool.get("name") or "").strip()
    if not pool_id:
        raise OnChainError("position.pool.id is missing or empty")
    collateral = position.get("collateral")
    if not isinstance(collateral, dict):
        raise OnChainError("position missing or invalid 'collateral'")
    coll_addr = (collateral.get("address") or "").strip()
    if not coll_addr:
        raise OnChainError("position.collateral.address is missing or empty")
    coll_symbol = (collateral.get("symbol") or "").strip()
    asset_addresses = [coll_addr]
    asset_symbols: dict[str, str] = {coll_addr: coll_symbol}
    if (position.get("type") or "").strip().lower() == "multiply":
        debt = position.get("debt")
        if isinstance(debt, dict):
            debt_addr = (debt.get("address") or "").strip()
            debt_symbol = (debt.get("symbol") or "").strip()
            if debt_addr and debt_addr not in asset_addresses:
                asset_addresses.append(debt_addr)
                asset_symbols[debt_addr] = debt_symbol
    chain_rates = await get_pool_rates_from_chain_async(client, pool_id, asset_addresses)
    assets = []
    for addr in asset_addresses:
        rates = chain_rates.get(addr)
        if not rates:
            raise OnChainError(f"Missing chain rates for asset {addr[:18]}...")
        supply_apr = rates.get("supply_apr")
        borrow_apr = rates.get("borrow_apr")
        if supply_apr is None or borrow_apr is None:
            raise OnChainError(f"Chain rates for {addr[:18]}... missing supply_apr or borrow_apr")
        stats: dict[str, object] = {
            "supplyApy": _rate_to_api_value(supply_apr),
            "borrowApr": _rate_to_api_value(borrow_apr),
            "lstApr": {"value": "0", "decimals": 18},
        }
        assets.append({
            "address": addr,
            "symbol": asset_symbols.get(addr, ""),
            "stats": stats,
        })
    return {"id": pool_id, "name": pool_name, "assets": assets}


def build_pool_from_chain(
    client: FullNodeClient,
    position: PositionLike,
) -> PoolFromChain:
    """
    Build a minimal pool dict from on-chain data for this position (sync wrapper).
    Expects position.pool.id, position.pool.name, position.collateral.address. Raises OnChainError on failure.
    """
    return asyncio.run(build_pool_from_chain_async(client, position))
