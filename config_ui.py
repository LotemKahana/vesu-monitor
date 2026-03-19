"""
Config UI: set default min APR and per-position min APR via browser.
Run: python config_ui.py (or VESU_CONFIG=path python config_ui.py), open http://127.0.0.1:5000
"""

import asyncio
import logging
import os
from pathlib import Path

import secrets

import yaml
from flask import Flask, redirect, render_template_string, request, session, url_for

logger = logging.getLogger(__name__)

from apr import position_apr_and_threshold, resolve_min_apr_for_position
from config import load_config, validate_config
from exceptions import AprError, ConfigError, OnChainError, VesuApiError
from vesu_api import fetch_positions

try:
    from onchain import FullNodeClient, build_pool_from_chain_async
except ImportError:
    FullNodeClient = None  # type: ignore[misc, assignment]
    build_pool_from_chain_async = None

try:
    from google.cloud import secretmanager
    from google.cloud.secretmanager_v1.types import SecretPayload

    _secretmanager_available = True
except ImportError:
    secretmanager = None  # type: ignore[assignment]
    SecretPayload = None  # type: ignore[misc, assignment]
    _secretmanager_available = False

app = Flask(__name__)
app.secret_key = os.environ.get("FLASK_SECRET_KEY", secrets.token_hex(32))
CONFIG_PATH = Path(os.environ.get("VESU_CONFIG", "config.yaml"))

UI_PASSWORD = os.environ.get("UI_PASSWORD", "")
TRIGGER_SECRET = os.environ.get("TRIGGER_SECRET", "")


def _is_authenticated() -> bool:
    return not UI_PASSWORD or session.get("authenticated") is True


def _is_cloud_run() -> bool:
    """True when running on Cloud Run (K_SERVICE is set)."""
    return bool(os.environ.get("K_SERVICE"))


def _get_project_id() -> str | None:
    """GCP project ID from env (Cloud Run sets GOOGLE_CLOUD_PROJECT)."""
    return os.environ.get("GCP_PROJECT_ID") or os.environ.get("GOOGLE_CLOUD_PROJECT") or None


def _add_secret_version(secret_id: str, payload_bytes: bytes) -> None:
    """Add a new version to the given secret in Secret Manager. Raises on failure."""
    if not _secretmanager_available or secretmanager is None:
        raise RuntimeError("google-cloud-secret-manager is required for saving on Cloud Run")
    project_id = _get_project_id()
    if not project_id:
        raise ValueError(
            "GCP project ID required for Secret Manager; set GOOGLE_CLOUD_PROJECT or GCP_PROJECT_ID"
        )
    parent = f"projects/{project_id}/secrets/{secret_id}"
    client = secretmanager.SecretManagerServiceClient()
    client.add_secret_version(
        parent=parent,
        payload=SecretPayload(data=payload_bytes),
    )


def _load_raw_config() -> dict:
    if not CONFIG_PATH.is_file():
        raise ConfigError(f"Config file not found: {CONFIG_PATH}")
    with open(CONFIG_PATH, "r", encoding="utf-8") as f:
        data = yaml.safe_load(f)
    return data or {}


def _get_positions_with_apr(wallet: str, default_min: float, form_min_by_id: dict, config_base):
    """Fetch positions and compute APR for each (all positions async in parallel). Return list of dicts for template; skip failed positions."""
    if build_pool_from_chain_async is None:
        raise VesuApiError("onchain module not available; cannot compute APR")
    rpc_url = (config_base.get("starknet_rpc_url") or "").strip()
    if not rpc_url:
        raise ConfigError("config: starknet_rpc_url is required")
    config = dict(config_base)
    config["wallet_address"] = wallet
    config["default_min_apr_percent"] = default_min
    # Build position_thresholds from form so resolve_min_apr uses form values when present
    thresholds = []
    for pid, val in form_min_by_id.items():
        if pid and val is not None and str(val).strip() != "":
            try:
                thresholds.append({"position_id": pid, "min_apr_percent": float(val)})
            except (TypeError, ValueError):
                pass
    config["position_thresholds"] = thresholds

    positions = fetch_positions(wallet)
    valid_positions: list[dict] = []
    for pos in positions:
        if not isinstance(pos, dict):
            continue
        pool_obj = pos.get("pool")
        if not isinstance(pool_obj, dict):
            continue
        pool_id = (pool_obj.get("id") or "").strip()
        if not pool_id:
            continue
        valid_positions.append(pos)

    client = FullNodeClient(node_url=rpc_url)
    # Flask runs in worker threads; asyncio.run() can fail with "no current event loop".
    # Create and set a loop for this thread, then run the gather.
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    try:
        pools = loop.run_until_complete(
            asyncio.gather(
                *[build_pool_from_chain_async(client, pos) for pos in valid_positions],
                return_exceptions=True,
            )
        )
    finally:
        loop.close()

    rows = []
    errors = []
    for pos, pool_result in zip(valid_positions, pools):
        pool_obj = pos.get("pool") or {}
        pool_id = (pool_obj.get("id") or "").strip()
        if isinstance(pool_result, BaseException):
            errors.append(f"{pool_obj.get('name', pool_id[:18])}: {pool_result}")
            continue
        try:
            row = position_apr_and_threshold(pos, pool_result, config, client)
        except (AprError, OnChainError, VesuApiError) as e:
            errors.append(f"{pool_obj.get('name', pool_id[:18])}: {e}")
            continue
        position_id = str(pos.get("id") or "")
        min_apr = form_min_by_id.get(position_id)
        if min_apr is not None and str(min_apr).strip() != "":
            try:
                row["min_apr_percent"] = float(min_apr)
            except (TypeError, ValueError):
                row["min_apr_percent"] = resolve_min_apr_for_position(pos, config)
        else:
            row["min_apr_percent"] = resolve_min_apr_for_position(pos, config)
        rows.append(row)
    return rows, errors


INDEX_HTML = """
<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>Vesu APR config</title>
  <style>
    body { font-family: system-ui, sans-serif; max-width: 900px; margin: 1rem auto; padding: 0 1rem; }
    label { display: block; margin-top: 0.5rem; }
    input[type="text"], input[type="number"] { width: 100%; max-width: 20rem; padding: 0.25rem; }
    button, .btn { margin-right: 0.5rem; margin-top: 0.5rem; padding: 0.35rem 0.75rem; cursor: pointer; }
    table { border-collapse: collapse; width: 100%; margin-top: 1rem; }
    th, td { border: 1px solid #ccc; padding: 0.35rem 0.5rem; text-align: left; }
    th { background: #f0f0f0; }
    .error { color: #c00; margin: 0.5rem 0; }
    .success { color: #060; margin: 0.5rem 0; }
    .section { margin-bottom: 1.5rem; }
    input.min-apr { width: 5rem; }
  </style>
</head>
<body>
  <h1>Vesu APR thresholds</h1>
  <p>Set default min APR and per-position min APR. The monitor reads config each cycle, so changes apply on the next check.</p>

  {% if config_error %}
  <p class="error">{{ config_error }}</p>
  <p>Create <code>config.yaml</code> with wallet_address, starknet_rpc_url, telegram_*, poll_interval_seconds (see CONFIG_SETUP.md).</p>
  {% endif %}

  <form method="post" action="{{ url_for('load') }}" class="section">
    <h2>Load positions</h2>
    <label>Wallet address <input type="text" name="wallet_address" value="{{ wallet_address or '' }}" placeholder="0x..."></label>
    <label>Default min APR (%) <input type="number" name="default_min_apr_percent" value="{{ default_min_apr_percent or 5 }}" step="0.01" min="0"></label>
    <button type="submit" name="action" value="load">Load positions</button>
  </form>

  {% if positions is not none %}
  <div class="section">
    {% if load_errors %}
    <p class="error">Some positions could not be loaded: {{ load_errors }}</p>
    {% endif %}
    {% if not positions %}
    <p>No positions found for this address.</p>
    {% else %}
    <form method="post" action="{{ url_for('save') }}">
      <input type="hidden" name="wallet_address" value="{{ wallet_address or '' }}">
      <label>Default min APR (%) <input type="number" name="default_min_apr_percent" value="{{ default_min_apr_percent or 5 }}" step="0.01" min="0"></label>
      <table>
        <thead>
          <tr>
            <th>Pool</th>
            <th>Type</th>
            <th>Collateral</th>
            <th>Debt</th>
            <th>Current APR %</th>
            <th>Min APR %</th>
          </tr>
        </thead>
        <tbody>
        {% for p in positions %}
          <tr>
            <td>{{ p.pool_name }}</td>
            <td>{{ p.type }}</td>
            <td>{{ p.collateral_symbol }}</td>
            <td>{{ p.debt_symbol or '-' }}</td>
            <td>{{ "%.2f"|format(p.apr_percent) }}</td>
            <td><input class="min-apr" type="number" name="min_apr_percent_{{ p.position_id }}" value="{{ p.min_apr_percent }}" step="0.01" min="0"></td>
          </tr>
        {% endfor %}
        </tbody>
      </table>
      <button type="submit" formaction="{{ url_for('load') }}" name="action" value="refresh">Refresh</button>
      <button type="submit">Save</button>
    </form>
    {% endif %}
  </div>
  {% endif %}

  {% if save_success %}
    {% if save_via_secret_manager %}
  <p class="success">Config updated in Secret Manager. Restart or redeploy the Cloud Run service for the new config to take effect.</p>
    {% else %}
  <p class="success">Config saved. Monitor will use new thresholds on next cycle.</p>
    {% endif %}
  {% endif %}
</body>
</html>
"""


LOGIN_HTML = """
<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>Vesu APR — Login</title>
  <style>
    body { font-family: system-ui, sans-serif; max-width: 400px; margin: 6rem auto; padding: 0 1rem; }
    input { width: 100%; padding: 0.4rem; margin-top: 0.3rem; box-sizing: border-box; }
    button { margin-top: 0.75rem; padding: 0.4rem 1rem; cursor: pointer; }
    .error { color: #c00; margin-top: 0.5rem; }
  </style>
</head>
<body>
  <h2>Vesu APR Monitor</h2>
  <form method="post">
    <label>Password <input type="password" name="password" autofocus></label>
    {% if error %}<p class="error">{{ error }}</p>{% endif %}
    <button type="submit">Login</button>
  </form>
</body>
</html>
"""


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        if request.form.get("password") == UI_PASSWORD:
            session["authenticated"] = True
            return redirect(url_for("index"))
        return render_template_string(LOGIN_HTML, error="Incorrect password")
    return render_template_string(LOGIN_HTML, error=None)


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


@app.route("/trigger", methods=["POST"])
def trigger():
    """Run one monitoring check. Called by Cloud Scheduler every 5 minutes."""
    if TRIGGER_SECRET and request.headers.get("X-Trigger-Secret") != TRIGGER_SECRET:
        return {"error": "Unauthorized"}, 403
    try:
        from monitor import run_one_check_async
        config = load_config(str(CONFIG_PATH))
    except Exception as e:
        logger.error("Trigger: config load failed: %s", e)
        return {"error": str(e)}, 500

    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    try:
        loop.run_until_complete(run_one_check_async(config))
    except Exception as e:
        logger.error("Trigger: check failed: %s", e)
        return {"error": str(e)}, 500
    finally:
        loop.close()

    return {"ok": True}, 200


@app.route("/")
def index():
    if not _is_authenticated():
        return redirect(url_for("login"))
    config_error = None
    wallet_address = ""
    default_min_apr_percent = 5.0
    try:
        cfg = load_config(str(CONFIG_PATH))
        wallet_address = cfg.get("wallet_address", "")
        default_min_apr_percent = cfg.get("default_min_apr_percent", 5.0)
    except (ConfigError, VesuApiError, OnChainError, AprError) as e:
        config_error = str(e)
    return render_template_string(
        INDEX_HTML,
        config_error=config_error,
        wallet_address=wallet_address,
        default_min_apr_percent=default_min_apr_percent,
        positions=None,
        load_errors=None,
        save_success=request.args.get("saved"),
        save_via_secret_manager=False,
    )


@app.route("/load", methods=["POST"])
def load():
    if not _is_authenticated():
        return redirect(url_for("login"))
    wallet_address = (request.form.get("wallet_address") or "").strip()
    if not wallet_address:
        return redirect(url_for("index"))
    logger.info("Load positions for wallet %s...", wallet_address[:18] + "..." if len(wallet_address) > 18 else wallet_address)
    try:
        default_min = float(request.form.get("default_min_apr_percent") or 5)
    except (TypeError, ValueError):
        default_min = 5.0
    form_min_by_id = {}
    for key, val in request.form.items():
        if key.startswith("min_apr_percent_") and val is not None:
            pid = key.replace("min_apr_percent_", "")
            form_min_by_id[pid] = val

    config_error = None
    try:
        config_base = load_config(str(CONFIG_PATH))
    except (ConfigError, VesuApiError, OnChainError, AprError) as e:
        config_error = str(e)
        return render_template_string(
            INDEX_HTML,
            config_error=config_error,
            wallet_address=wallet_address,
            default_min_apr_percent=default_min,
            positions=None,
            load_errors=None,
            save_success=False,
            save_via_secret_manager=False,
        )

    # Pre-fill min APR from current config when form didn't submit a value (e.g. first Load)
    for t in config_base.get("position_thresholds") or []:
        pid = t.get("position_id")
        if pid is not None and str(pid) not in form_min_by_id:
            form_min_by_id[str(pid)] = t.get("min_apr_percent")

    # Use config's default min APR if form didn't send one (e.g. missing field)
    if request.form.get("default_min_apr_percent") in (None, ""):
        default_min = float(config_base.get("default_min_apr_percent", 5.0))

    load_errors = None
    positions = None
    try:
        positions, errs = _get_positions_with_apr(wallet_address, default_min, form_min_by_id, config_base)
        if errs:
            load_errors = "; ".join(errs[:5])
            if len(errs) > 5:
                load_errors += f" (+{len(errs) - 5} more)"
    except Exception as e:
        load_errors = str(e)
        positions = []

    return render_template_string(
        INDEX_HTML,
        config_error=config_error,
        wallet_address=wallet_address,
        default_min_apr_percent=default_min,
        positions=positions,
        load_errors=load_errors,
        save_success=False,
        save_via_secret_manager=False,
    )


@app.route("/save", methods=["POST"])
def save():
    if not _is_authenticated():
        return redirect(url_for("login"))
    logger.info("Save config")
    wallet_address = (request.form.get("wallet_address") or "").strip()
    try:
        default_min = float(request.form.get("default_min_apr_percent") or 5)
    except (TypeError, ValueError):
        default_min = 5.0
    try:
        raw = _load_raw_config()
    except ConfigError as e:
        return redirect(url_for("index") + "?error=" + str(e).replace(" ", "+"))

    raw["default_min_apr_percent"] = default_min
    if wallet_address:
        raw["wallet_address"] = wallet_address
    thresholds = []
    form_min_by_id = {}
    for key, val in request.form.items():
        if key.startswith("min_apr_percent_") and val is not None and str(val).strip() != "":
            try:
                pid = key.replace("min_apr_percent_", "")
                thresholds.append({"position_id": pid, "min_apr_percent": float(val)})
                form_min_by_id[pid] = val
            except (TypeError, ValueError):
                pass
    raw["position_thresholds"] = thresholds

    yaml_bytes = yaml.safe_dump(
        raw,
        default_flow_style=False,
        allow_unicode=True,
        sort_keys=False,
    ).encode("utf-8")

    try:
        with open(CONFIG_PATH, "wb") as f:
            f.write(yaml_bytes)
    except OSError:
        # Read-only filesystem (e.g. Cloud Run secret mount). Use Secret Manager only on Cloud Run.
        config_error = None
        load_errors = None
        positions = []
        if not _is_cloud_run():
            config_error = "Config file is read-only; cannot save."
            try:
                config_base = validate_config(raw)
                positions, errs = _get_positions_with_apr(
                    wallet_address, default_min, form_min_by_id, config_base
                )
                if errs:
                    load_errors = "; ".join(errs[:5])
                    if len(errs) > 5:
                        load_errors += f" (+{len(errs) - 5} more)"
            except Exception as e:
                load_errors = str(e)
            return render_template_string(
                INDEX_HTML,
                config_error=config_error,
                wallet_address=wallet_address,
                default_min_apr_percent=default_min,
                positions=positions,
                load_errors=load_errors,
                save_success=False,
                save_via_secret_manager=False,
            )
        secret_id = os.environ.get("VESU_CONFIG_SECRET")
        if not secret_id:
            config_error = (
                "Config is read-only. Set VESU_CONFIG_SECRET to save via Secret Manager."
            )
            try:
                config_base = validate_config(raw)
                positions, errs = _get_positions_with_apr(
                    wallet_address, default_min, form_min_by_id, config_base
                )
                if errs:
                    load_errors = "; ".join(errs[:5])
                    if len(errs) > 5:
                        load_errors += f" (+{len(errs) - 5} more)"
            except Exception as e:
                load_errors = str(e)
            return render_template_string(
                INDEX_HTML,
                config_error=config_error,
                wallet_address=wallet_address,
                default_min_apr_percent=default_min,
                positions=positions,
                load_errors=load_errors,
                save_success=False,
                save_via_secret_manager=False,
            )
        if not _secretmanager_available:
            config_error = (
                "google-cloud-secret-manager dependency is required for saving on Cloud Run."
            )
            try:
                config_base = validate_config(raw)
                positions, errs = _get_positions_with_apr(
                    wallet_address, default_min, form_min_by_id, config_base
                )
                if errs:
                    load_errors = "; ".join(errs[:5])
                    if len(errs) > 5:
                        load_errors += f" (+{len(errs) - 5} more)"
            except Exception as e:
                load_errors = str(e)
            return render_template_string(
                INDEX_HTML,
                config_error=config_error,
                wallet_address=wallet_address,
                default_min_apr_percent=default_min,
                positions=positions,
                load_errors=load_errors,
                save_success=False,
                save_via_secret_manager=False,
            )
        try:
            _add_secret_version(secret_id, yaml_bytes)
        except Exception as e:
            logger.warning("Secret Manager save failed: %s", e)
            config_error = f"Failed to update Secret Manager: {e}"
            positions = []
            try:
                config_base = validate_config(raw)
                positions, errs = _get_positions_with_apr(
                    wallet_address, default_min, form_min_by_id, config_base
                )
                if errs:
                    load_errors = "; ".join(errs[:5])
                    if len(errs) > 5:
                        load_errors += f" (+{len(errs) - 5} more)"
            except Exception as e2:
                load_errors = str(e2)
            return render_template_string(
                INDEX_HTML,
                config_error=config_error,
                wallet_address=wallet_address,
                default_min_apr_percent=default_min,
                positions=positions,
                load_errors=load_errors,
                save_success=False,
                save_via_secret_manager=False,
            )
        # Success: re-render using validated raw (do not re-read file).
        logger.info("Config saved to Secret Manager")
        config_base = validate_config(raw)
        load_errors = None
        try:
            positions, errs = _get_positions_with_apr(
                wallet_address, default_min, form_min_by_id, config_base
            )
            if errs:
                load_errors = "; ".join(errs[:5])
                if len(errs) > 5:
                    load_errors += f" (+{len(errs) - 5} more)"
        except Exception as e:
            load_errors = str(e)
        return render_template_string(
            INDEX_HTML,
            config_error=None,
            wallet_address=wallet_address,
            default_min_apr_percent=default_min,
            positions=positions,
            load_errors=load_errors,
            save_success=True,
            save_via_secret_manager=True,
        )

    # File write succeeded: keep current behavior.
    logger.info("Config saved to file")
    config_error = None
    try:
        config_base = load_config(str(CONFIG_PATH))
    except (ConfigError, VesuApiError, OnChainError, AprError) as e:
        config_error = str(e)
        return render_template_string(
            INDEX_HTML,
            config_error=config_error,
            wallet_address=wallet_address,
            default_min_apr_percent=default_min,
            positions=None,
            load_errors=None,
            save_success=True,
            save_via_secret_manager=False,
        )
    load_errors = None
    positions = []
    try:
        positions, errs = _get_positions_with_apr(
            wallet_address, default_min, form_min_by_id, config_base
        )
        if errs:
            load_errors = "; ".join(errs[:5])
            if len(errs) > 5:
                load_errors += f" (+{len(errs) - 5} more)"
    except Exception as e:
        load_errors = str(e)
    return render_template_string(
        INDEX_HTML,
        config_error=config_error,
        wallet_address=wallet_address,
        default_min_apr_percent=default_min,
        positions=positions,
        load_errors=load_errors,
        save_success=True,
        save_via_secret_manager=False,
    )


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    host = os.environ.get("FLASK_HOST", "0.0.0.0")
    port = int(os.environ.get("PORT", "5000"))
    logger.info("Starting UI on %s:%s", host, port)
    app.run(host=host, port=port, debug=False)
