# Configuration setup guide

Follow these steps to get every value needed for `config.yaml`.

## 1. Copy the example config

```bash
cp config.example.yaml config.yaml
```

Then edit `config.yaml` and fill in the values below.

---

## 2. Wallet address (Starknet)

**What it is:** The Starknet address that holds your Vesu positions.

**How to get it:**
- From your wallet (ArgentX, Braavos, etc.): copy your account address (starts with `0x`).
- Or use the one from the [Vesu positions API](https://api.vesu.xyz/positions?walletAddress=YOUR_ADDRESS) — replace `YOUR_ADDRESS` and you should see your positions in the JSON.

**Example:** `"0x06776d7c684f3a341edd5fc3d0660871c2bd12f31496f3e7a8a05b20297500c6"`

---

## 3. Telegram bot token

**What it is:** A secret token that lets the bot send messages to Telegram on your behalf.

**How to get it:**
1. Open Telegram and search for **@BotFather**.
2. Send `/newbot` and follow the prompts (name and username for your bot).
3. BotFather replies with a **token** like `123456789:ABCdefGHI...`. Copy that entire string.
4. Paste it into `config.yaml` as `telegram_bot_token`.

**Important:** Don’t share this token; it’s like a password.

---

## 4. Telegram chat ID

**What it is:** The ID of the chat where the bot will send alerts (usually your private chat with the bot).

**How to get it:**
1. In Telegram, search for your bot by its username and **Start** a chat (or send it any message).
2. In a browser, open (replace `YOUR_BOT_TOKEN` with the token from step 3):
   ```
   https://api.telegram.org/botYOUR_BOT_TOKEN/getUpdates
   ```
3. In the JSON, find `"chat":{"id": 123456789}`. The number `123456789` is your `chat_id`.
4. Put it in `config.yaml` as `telegram_chat_id` (as a number or string, e.g. `123456789` or `"123456789"`).

**Alternative:** Send a message to your bot, then use [@userinfobot](https://t.me/userinfobot) in the same chat — it sometimes shows an ID you can use, or you can rely on `getUpdates` as above.

---

## 5. Starknet RPC URL (required)

**What it is:** A Starknet RPC endpoint used to read pool state on-chain (no Pool API fallback).

**How to get it:**
- **Alchemy:** Go to [alchemy.com](https://www.alchemy.com/), create an app for Starknet Mainnet, then copy the HTTPS URL (e.g. `https://starknet-mainnet.g.alchemy.com/v2/YOUR_API_KEY`). Use the v0.10 endpoint if shown (e.g. `.../starknet/version/rpc/v0_10/YOUR_KEY`).
- **Other providers:** Chainstack, Infura, or any Starknet JSON-RPC URL. Paste it into `starknet_rpc_url`.

**Example:** `"https://starknet-mainnet.g.alchemy.com/starknet/version/rpc/v0_10/abc123..."`

---

## 6. Poll interval (seconds)

**What it is:** How often the bot checks your positions.

**Suggested:** `300` (every 5 minutes). Use a larger number (e.g. `3600`) for less frequent checks.

---

## 7. Default minimum APR (%)

**What it is:** The minimum APR (%) below which the bot will alert for any position that doesn’t match a more specific rule.

**Example:** `5` means “alert me if any position’s APR goes below 5%” (unless a per-position rule says otherwise).

---

## 8. Per-position thresholds (optional)

**What it is:** Different minimum APR for specific positions (by pool name + collateral, or pool id).

**Example:**
- Alert if “Re7 STRK” pool, xSTRK collateral, goes below 10%: use `pool_name: "Re7 STRK"` and `collateral_symbol: "xSTRK"`, `min_apr_percent: 10`.
- Alert if a specific pool (by contract address) goes below 3%: use `pool_id: "0x03a84..."` and `min_apr_percent: 3`.

First matching rule wins; if none match, `default_min_apr_percent` is used.

---

## 9. Alert cooldown (optional)

**What it is:** Don’t send another “below threshold” alert for the same position within this many seconds.

**Default:** `3600` (1 hour). You can change it or leave it commented out in `config.yaml`.

---

## Minimal `config.yaml` checklist

Before running, ensure you have:

- [ ] `wallet_address` — your Starknet address
- [ ] `telegram_bot_token` — from @BotFather
- [ ] `telegram_chat_id` — from getUpdates (after messaging your bot)
- [ ] `poll_interval_seconds` — e.g. 300
- [ ] `starknet_rpc_url` — e.g. Alchemy Starknet mainnet URL
- [ ] `default_min_apr_percent` — e.g. 5

Then run:

```bash
source venv/bin/activate
python monitor.py --once
```

If that works, run without `--once` to keep monitoring periodically.
