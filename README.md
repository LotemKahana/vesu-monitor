# Vesu position APR monitor

Monitors your Starknet Vesu positions and sends a Telegram alert when any position’s APR falls below your configured threshold. Pool data is read **on-chain only** (Starknet RPC). Supports **per-position** minimum APR.

## Setup

1. **Python 3** (3.10+ recommended).

2. **Create and use a virtual environment**

   ```bash
   python3 -m venv venv
   source venv/bin/activate   # On Windows: venv\Scripts\activate
   pip install -r requirements.txt
   ```

3. **Config**

   - Copy `config.example.yaml` to `config.yaml`.
   - See **[CONFIG_SETUP.md](CONFIG_SETUP.md)** for step-by-step instructions to get each value (wallet, Telegram bot + chat ID, Starknet RPC URL, etc.).
   - Set:
     - `wallet_address` — your Starknet wallet address (hex).
     - `telegram_bot_token` — from [@BotFather](https://t.me/BotFather).
     - `telegram_chat_id` — your chat ID (e.g. from [@userinfobot](https://t.me/userinfobot) or by messaging your bot and calling `getUpdates`).
     - `poll_interval_seconds` — how often to check (e.g. 300).
     - `starknet_rpc_url` — Starknet RPC endpoint (e.g. Alchemy) to read pool state on-chain (required).
     - `default_min_apr_percent` — default minimum APR (%) for positions that don’t match any rule.
   - Optionally set `position_thresholds` to use different minimum APR per position (see below).

## Config file format

- **Required**: `wallet_address`, `telegram_bot_token`, `telegram_chat_id`, `poll_interval_seconds`, `starknet_rpc_url`.
- **Default APR**: `default_min_apr_percent` (number, e.g. 5).
- **Per-position overrides**: `position_thresholds` — list of rules. First match wins. Each rule has `min_apr_percent` and one of:
  - `position_id` — full API position id.
  - `pool_id` — pool contract address (hex).
  - `pool_name` + `collateral_symbol` — e.g. `pool_name: "Re7 STRK"`, `collateral_symbol: "xSTRK"`.
- **Optional**: `alert_cooldown_seconds` — don’t re-alert the same position within this many seconds (default 3600).

Example:

```yaml
wallet_address: "0x..."
telegram_bot_token: "123:ABC..."
telegram_chat_id: "456"
poll_interval_seconds: 300
default_min_apr_percent: 5
position_thresholds:
  - pool_name: "Re7 STRK"
    collateral_symbol: "xSTRK"
    min_apr_percent: 10
  - pool_id: "0x03a8416bf20d036df5b1cf3447630a2e1cb04685f6b0c3a70ed7fb1473548ecf"
    min_apr_percent: 3
starknet_rpc_url: "https://starknet-mainnet.g.alchemy.com/..."
```

## Run

Activate the venv first (`source venv/bin/activate`), then:

- **Periodic (default)** — run forever, check every `poll_interval_seconds`:

  ```bash
  python monitor.py
  ```

  Or with a custom config path:

  ```bash
  python monitor.py --config /path/to/config.yaml
  ```

- **Single check** — one run then exit (e.g. for cron or testing):

  ```bash
  python monitor.py --once
  ```

  For cron, use the venv’s Python: `path/to/vesu-monitoring/venv/bin/python path/to/vesu-monitoring/monitor.py --once`

## Config UI

You can set **default min APR** and **per-position min APR** in a browser:

1. Ensure `config.yaml` exists (see [CONFIG_SETUP.md](CONFIG_SETUP.md)).
2. Run the UI: `python config_ui.py` (or `VESU_CONFIG=/path/to/config.yaml python config_ui.py`).
3. Open **http://127.0.0.1:5000**, enter your wallet address, then click **Load positions**.
4. Adjust the default and each position's **Min APR %**, then click **Refresh** to re-fetch current APRs (keeps your min values), or **Save** to write to `config.yaml`.

The monitor **reloads the config file on every check**, so changes saved in the UI take effect on the next poll without restarting the monitor.

## Telegram

1. Create a bot with [@BotFather](https://t.me/BotFather), copy the token into `telegram_bot_token`.
2. Get your `chat_id`: send a message to your bot, then open  
   `https://api.telegram.org/bot<TOKEN>/getUpdates` and read `result.message.chat.id`, or use [@userinfobot](https://t.me/userinfobot) in the same chat.

## Behaviour

- **Earn positions**: APR = supply (lending) APR of the market where you supplied.
- **Multiply positions**: APR = Net APR (glossary formula using multiplier, asset APR, lending APR, borrow APR).
- If any position’s APR is below its resolved minimum, the bot sends one Telegram message listing those positions (pool, type, collateral/debt, current APR %, threshold %).
- The same position is not alerted again within `alert_cooldown_seconds` (default 1 hour).
- Pool data is read only from chain via `starknet_rpc_url` (ABI via `starknet_getClassAt`, then pool view calls). There is no Pool API fallback.

## License

Use and modify as you like.
