# hub-trading

Trading module for Home Hub. **Paper only: it never places an order. Not financial advice.**
Market data is read-only, signals and valuations are plain arithmetic (no AI model decides
anything), and any real trade is yours to make, by hand, at your own risk.

## What it does

- **Spider**: collects market news and scheduled events (central banks, US statistics, public RSS
  feeds) into one store and shows the crawl as a live map at `/trading/spider`. It follows
  robots.txt. Check each site's terms before you use a feed.
- **Paper signals** (command line): sleeve A dual momentum, B quality, C breakouts (or the Magic
  Formula) and the Opportunity Hunter. A risk layer checks each signal (1 % risk per trade, daily
  and weekly loss stops, a drawdown switch per sleeve). Fills go to a paper ledger; backtests run
  on the same rules.
- **Contrarian** (sleeve D, `/trading/contrarian`): values companies from SEC filings, lists good
  ones that fell a lot, and keeps a journal of buys and sales you type in. It only records.

## Commands

Run `uv run python -m homehub_trading ...`, with `HUB_DATABASE_URL` set for the database:

```bash
migrate                                      # create the tables
spider run                                   # every source that is due
collect daily                                # price bars (IB Gateway by default)
signals run daily --dry-run
paper status
backtest all --source synthetic              # no data or key needed; the numbers mean nothing
contrarian backfill                          # then: contrarian daily | weekly | events
```

Nothing runs by itself: call the jobs from cron or a systemd timer.

## Settings (all optional)

| variable | example | what |
|---|---|---|
| `HUB_TRADING_DATA_DIR` | `/data/trading` | caches, paper ledger, backtests |
| `HUB_TRADING_CAPITAL_EUR` | `100000` | paper capital (default) |
| `HUB_TRADING_SPLIT` | `A=0.34,B=0.33,C=0.33` | split between the sleeves (default) |
| `HUB_TRADING_OH_PCT` / `HUB_TRADING_D_PCT` | `0.1` / `0` | Opportunity Hunter and Contrarian shares, off the top (defaults) |
| `HUB_TRADING_SEC_CONTACT` | `you@example.com` | the SEC wants a contact; no filings without it |
| `HUB_TRADING_BOT_CONTACT` | `https://example.com/bot` | contact for Wikipedia (`universe update`) |
| `HUB_TRADING_FRED_API_KEY` | `your-key` | release dates from FRED (free key) |
| `HUB_TRADING_EOD_PROVIDER` | `manual` | Contrarian prices: `manual`, `massive`, `eodhd`, `ibkr`, `csv` |
| `HUB_TRADING_ALERT_CMD` | `/usr/local/bin/send-message` | gets one alert line on stdin; empty = print only |

The full lists are at the top of `src/homehub_trading/settings.py` and `config.py`.

**Alerts from the host.** If the sender runs outside the container, leave `HUB_TRADING_ALERT_CMD`
empty: `contrarian alerts pull` prints due lines as JSON, `contrarian alerts ack ID` confirms them.

## Tests (no network, made-up data)

In this folder, after `pnpm install` in the repo's `web/`:

```bash
uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run pytest -q
cd ui && ../../../web/node_modules/.bin/tsc --noEmit -p tsconfig.json
../../../web/node_modules/.bin/vitest run
```
