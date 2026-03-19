"""
Vesu position APR monitor: run periodically, alert via Telegram when position APR is below threshold.
"""

import argparse
import asyncio
import logging
import sys
import time
from pathlib import Path

from apr import position_apr_and_threshold
from config import load_config, ValidatedConfig
from exceptions import VesuMonitoringError
from telegram_notify import format_below_threshold_message, format_error_message, send_telegram_message
from vesu_api import fetch_positions

try:
    from onchain import FullNodeClient, build_pool_from_chain_async
except ImportError as e:
    FullNodeClient = None  # type: ignore[misc, assignment]
    build_pool_from_chain_async = None  # type: ignore[misc, assignment]
    _onchain_import_error: BaseException | None = e
else:
    _onchain_import_error = None

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger(__name__)


async def run_one_check_async(config: ValidatedConfig) -> None:
    """Fetch positions, compute APRs in parallel, send Telegram if any below threshold (subject to cooldown). Raises on unexpected data."""
    wallet = config["wallet_address"]
    positions = fetch_positions(wallet)
    if not positions:
        logger.info("No positions found for %s", wallet[:16] + "...")
        return

    rpc_url = config["starknet_rpc_url"]
    if not rpc_url or not str(rpc_url).strip():
        raise VesuMonitoringError("config starknet_rpc_url is required to compute on-chain APR")
    if build_pool_from_chain_async is None:
        raise VesuMonitoringError(
            "onchain module not available; cannot build pool from chain"
        ) from _onchain_import_error

    # Validate positions and collect valid ones for async pool build
    valid_positions: list[dict] = []
    for pos in positions:
        if not isinstance(pos, dict):
            raise VesuMonitoringError(f"Position must be a dict, got {type(pos).__name__}")
        pool_obj = pos.get("pool")
        if not isinstance(pool_obj, dict):
            raise VesuMonitoringError("Position missing or invalid 'pool'")
        pool_id = (pool_obj.get("id") or "").strip()
        if not pool_id:
            raise VesuMonitoringError("Position missing pool.id")
        valid_positions.append(pos)

    client = FullNodeClient(node_url=rpc_url)
    pools = await asyncio.gather(
        *[build_pool_from_chain_async(client, pos) for pos in valid_positions],
        return_exceptions=True,
    )

    # Run position_apr_and_threshold in a thread executor: it calls get_lst_apr_decimal
    # which uses sync starknet client (AsyncToSync); that cannot run in the same thread as the event loop.
    def _run_apr(cfg, p, pool):
        sync_client = FullNodeClient(node_url=cfg["starknet_rpc_url"])
        return position_apr_and_threshold(p, pool, cfg, sync_client)

    loop = asyncio.get_running_loop()
    results = []
    errors: list[str] = []
    for pos, pool_result in zip(valid_positions, pools):
        if isinstance(pool_result, BaseException):
            msg = f"Pool build failed for position {pos.get('id')}: {pool_result}"
            logger.warning(msg)
            errors.append(msg)
            continue
        row = await loop.run_in_executor(
            None,
            lambda p=pos, pool=pool_result, cfg=config: _run_apr(cfg, p, pool),
        )
        results.append(row)

    if errors:
        cooldown_sec = config["alert_cooldown_seconds"]
        now = time.time()
        last_error_alert: dict[str, float] = getattr(run_one_check_async, "_last_error_alert", {})
        run_one_check_async._last_error_alert = last_error_alert  # type: ignore[attr-defined]
        if now - last_error_alert.get("errors", 0) >= cooldown_sec:
            last_error_alert["errors"] = now
            try:
                send_telegram_message(
                    config["telegram_bot_token"],
                    config["telegram_chat_id"],
                    format_error_message(errors),
                )
            except Exception:
                logger.warning("Failed to send error notification to Telegram")

    below = [r for r in results if r["below_threshold"]]
    if not below:
        logger.info("All %s position(s) at or above threshold", len(results))
        return

    cooldown_sec = config["alert_cooldown_seconds"]
    now = time.time()
    last_alert: dict[str, float] = getattr(run_one_check_async, "_last_alert", {})
    run_one_check_async._last_alert = last_alert  # type: ignore[attr-defined]
    still_alert = []
    for r in below:
        pid = str(r.get("position_id", ""))
        if pid and (now - last_alert.get(pid, 0)) < cooldown_sec:
            continue
        still_alert.append(r)
        if pid:
            last_alert[pid] = now

    if not still_alert:
        logger.info("Below-threshold positions in cooldown, skipping alert")
        return

    msg = format_below_threshold_message(still_alert)
    send_telegram_message(
        config["telegram_bot_token"],
        config["telegram_chat_id"],
        msg,
    )
    logger.info("Sent Telegram alert for %s position(s)", len(still_alert))


def main() -> None:
    parser = argparse.ArgumentParser(description="Vesu position APR monitor")
    parser.add_argument(
        "--config",
        "-c",
        default=None,
        help="Path to config file (default: config.yaml)",
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="Run one check and exit (default: run periodically)",
    )
    args = parser.parse_args()
    config_path = args.config or Path("config.yaml")
    try:
        config = load_config(str(config_path))
    except VesuMonitoringError:
        sys.exit(1)

    if args.once:
        asyncio.run(run_one_check_async(config))
        return

    logger.info("Starting periodic monitor (config reloaded each cycle)")
    while True:
        try:
            config = load_config(str(config_path))
        except VesuMonitoringError:
            logger.exception("Config load failed")
            sys.exit(1)
        try:
            asyncio.run(run_one_check_async(config))
        except VesuMonitoringError as e:
            logger.exception("Check failed")
            try:
                send_telegram_message(
                    config["telegram_bot_token"],
                    config["telegram_chat_id"],
                    format_error_message([f"Check failed: {e}"]),
                )
            except Exception:
                pass
            sys.exit(1)
        interval = config["poll_interval_seconds"]
        logger.info("Next check in %s seconds", interval)
        time.sleep(interval)
        logger.info("Woke up after sleep, starting next check")


if __name__ == "__main__":
    main()
