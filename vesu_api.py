"""Fetch Vesu positions from the REST API. Pool data is read on-chain only."""

import logging

import requests

from config import VESU_POSITIONS_URL
from exceptions import VesuApiError

logger = logging.getLogger(__name__)

# Position from API (nested dicts: pool, collateral, debt, type, id, ltv, ...).
PositionFromApi = dict[str, object]


def fetch_positions(wallet_address: str) -> list[PositionFromApi]:
    """Fetch positions for a wallet. Raises VesuApiError on request failure or unexpected response."""
    if not wallet_address or not str(wallet_address).strip():
        raise VesuApiError("wallet_address must be non-empty")
    url = f"{VESU_POSITIONS_URL}?walletAddress={wallet_address}"
    try:
        r = requests.get(url, timeout=30)
        r.raise_for_status()
    except requests.RequestException as e:
        logger.warning("Positions API request failed: %s", e)
        raise VesuApiError(f"Positions API request failed: {e}") from e
    try:
        data = r.json()
    except ValueError as e:
        raise VesuApiError(f"Positions API response is not valid JSON: {e}") from e
    if not isinstance(data, dict):
        raise VesuApiError(f"Positions API response must be a JSON object, got {type(data).__name__}")
    raw = data.get("data")
    if raw is None:
        raise VesuApiError("Positions API response missing 'data' key")
    if not isinstance(raw, list):
        raise VesuApiError(f"Positions API response 'data' must be a list, got {type(raw).__name__}")
    logger.info("Fetched %s position(s) for wallet", len(raw))
    return raw
