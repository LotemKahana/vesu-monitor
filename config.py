"""Load and validate configuration from YAML or JSON file."""

import json
import os
from pathlib import Path
from typing import Any, TypedDict

from exceptions import ConfigError

# Positions API is required to list wallet positions (no on-chain index for "my positions").
VESU_POSITIONS_URL = "https://api.vesu.xyz/positions"

# Raw file content: string/number/list/dict values.
RawConfig = dict[str, Any]


class PositionThresholdRule(TypedDict, total=False):
    """One rule in position_thresholds. All keys optional except min_apr_percent when rule is used."""
    min_apr_percent: float
    position_id: str
    pool_id: str
    pool_name: str
    collateral_symbol: str


class ValidatedConfig(TypedDict):
    """Validated config returned by load_config / validate_config."""
    wallet_address: str
    telegram_bot_token: str
    telegram_chat_id: str
    poll_interval_seconds: int
    default_min_apr_percent: float
    position_thresholds: list[PositionThresholdRule]
    starknet_rpc_url: str
    alert_cooldown_seconds: int


def _load_yaml(path: Path) -> RawConfig:
    try:
        import yaml
    except ImportError as e:
        raise ConfigError("PyYAML is required for YAML config. Install with: pip install PyYAML") from e
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = yaml.safe_load(f)
    except OSError as e:
        raise ConfigError(f"Cannot read config file {path}: {e}") from e
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise ConfigError(f"Config file must be a YAML/JSON object, got {type(data).__name__}")
    return data


def _load_json(path: Path) -> RawConfig:
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except OSError as e:
        raise ConfigError(f"Cannot read config file {path}: {e}") from e
    except json.JSONDecodeError as e:
        raise ConfigError(f"Invalid JSON in config file {path}: {e}") from e
    if not isinstance(data, dict):
        raise ConfigError(f"Config file must be a JSON object, got {type(data).__name__}")
    return data


def load_config(config_path: str | Path | None = None) -> ValidatedConfig:
    path = Path(config_path or os.environ.get("VESU_CONFIG", "config.yaml"))
    if not path.is_file():
        raise ConfigError(f"Config file not found: {path}")

    if path.suffix.lower() in (".yaml", ".yml"):
        raw = _load_yaml(path)
    elif path.suffix.lower() == ".json":
        raw = _load_json(path)
    else:
        raw = _load_yaml(path) if path.exists() else {}

    return validate_config(raw)


def validate_config(raw: RawConfig) -> ValidatedConfig:
    required = ("wallet_address", "telegram_bot_token", "telegram_chat_id", "poll_interval_seconds", "starknet_rpc_url")
    for key in required:
        if not raw.get(key):
            raise ConfigError(f"Missing required config key: {key}")

    wallet = raw["wallet_address"]
    if not isinstance(wallet, str) or not wallet.strip():
        raise ConfigError("config: wallet_address must be a non-empty string")

    poll = raw["poll_interval_seconds"]
    try:
        poll_int = int(poll)
    except (TypeError, ValueError) as e:
        raise ConfigError("config: poll_interval_seconds must be an integer") from e
    if poll_int < 1:
        raise ConfigError("config: poll_interval_seconds must be >= 1")

    default_apr = raw.get("default_min_apr_percent")
    if default_apr is not None:
        try:
            default_apr = float(default_apr)
        except (TypeError, ValueError) as e:
            raise ConfigError("config: default_min_apr_percent must be a number") from e
        if default_apr < 0:
            raise ConfigError("config: default_min_apr_percent must be >= 0")

    thresholds = raw.get("position_thresholds") or []
    if not isinstance(thresholds, list):
        raise ConfigError("config: position_thresholds must be a list")
    for i, rule in enumerate(thresholds):
        if not isinstance(rule, dict):
            raise ConfigError(f"config: position_thresholds[{i}] must be an object")
        min_apr = rule.get("min_apr_percent")
        if min_apr is not None:
            try:
                rule["min_apr_percent"] = float(min_apr)
            except (TypeError, ValueError) as e:
                raise ConfigError(f"config: position_thresholds[{i}].min_apr_percent must be a number") from e

    # If no default and no rules, we still allow it (could mean "alert on any drop" with thresholds only)
    if default_apr is None and not thresholds:
        raw["default_min_apr_percent"] = 0.0

    return {
        "wallet_address": wallet.strip(),
        "telegram_bot_token": str(raw["telegram_bot_token"]).strip(),
        "telegram_chat_id": str(raw["telegram_chat_id"]).strip(),
        "poll_interval_seconds": poll_int,
        "default_min_apr_percent": float(default_apr) if default_apr is not None else 5.0,
        "position_thresholds": thresholds,
        "starknet_rpc_url": _strip_starknet_rpc_url(raw["starknet_rpc_url"]),
        "alert_cooldown_seconds": int(raw.get("alert_cooldown_seconds") or 3600),
    }


def _strip_starknet_rpc_url(value: object) -> str:
    s = (value or "").strip() if value is not None else ""
    if not s:
        raise ConfigError("config: starknet_rpc_url must be a non-empty string")
    return s
