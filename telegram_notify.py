"""Send Telegram messages via Bot API."""

import logging

import requests

from apr import AprThresholdResult
from exceptions import TelegramError

logger = logging.getLogger(__name__)

TELEGRAM_SEND_URL = "https://api.telegram.org/bot{token}/sendMessage"


def send_telegram_message(
    bot_token: str,
    chat_id: str,
    text: str,
) -> None:
    """Send a text message to the given chat. Raises TelegramError on failure."""
    if not bot_token or not str(bot_token).strip():
        raise TelegramError("bot_token must be non-empty")
    if not chat_id or not str(chat_id).strip():
        raise TelegramError("chat_id must be non-empty")
    url = TELEGRAM_SEND_URL.format(token=bot_token)
    try:
        r = requests.post(
            url,
            json={"chat_id": chat_id, "text": text},
            timeout=15,
        )
        r.raise_for_status()
        logger.info("Telegram message sent")
    except requests.RequestException as e:
        logger.warning("Telegram send failed: %s", e)
        raise TelegramError(f"Telegram send failed: {e}") from e


def format_error_message(errors: list[str]) -> str:
    """Format a list of error strings into one Telegram message."""
    lines = ["Vesu monitor error(s):"]
    for e in errors:
        lines.append(f"• {e}")
    return "\n".join(lines)


def format_below_threshold_message(positions: list[AprThresholdResult]) -> str:
    """Format a list of positions into one message. Raises TelegramError if required keys missing."""
    if not positions:
        raise TelegramError("positions list must not be empty")
    lines = ["Vesu APR alert: position(s) below threshold"]
    required = ("pool_name", "type", "collateral_symbol", "apr_percent", "min_apr_percent")
    for i, p in enumerate(positions):
        if not isinstance(p, dict):
            raise TelegramError(f"positions[{i}] must be a dict, got {type(p).__name__}")
        for key in required:
            if key not in p:
                raise TelegramError(f"positions[{i}] missing required key: {key}")
        pool = p["pool_name"]
        typ = p["type"]
        coll = p["collateral_symbol"]
        apr = p["apr_percent"]
        min_apr = p["min_apr_percent"]
        if typ == "multiply":
            debt = p.get("debt_symbol")
            if debt is None:
                raise TelegramError(f"positions[{i}] type is multiply but 'debt_symbol' missing")
            lines.append(f"• {pool} | {typ}: {coll}/{debt} — APR {apr}% (min {min_apr}%)")
        else:
            lines.append(f"• {pool} | {typ}: {coll} — APR {apr}% (min {min_apr}%)")
    return "\n".join(lines)
