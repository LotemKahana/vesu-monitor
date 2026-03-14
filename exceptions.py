"""Domain exceptions: raise on unexpected input or response instead of returning None/defaults."""


class VesuMonitoringError(Exception):
    """Base for all vesu-monitoring errors."""


class ConfigError(VesuMonitoringError):
    """Invalid or missing configuration."""


class VesuApiError(VesuMonitoringError):
    """Vesu API request failed or response shape unexpected."""


class OnChainError(VesuMonitoringError):
    """Starknet RPC / pool contract call failed or response unexpected."""


class AprError(VesuMonitoringError):
    """APR computation failed due to missing or invalid data."""


class TelegramError(VesuMonitoringError):
    """Telegram send failed or message data unexpected."""
