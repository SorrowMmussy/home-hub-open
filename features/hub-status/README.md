# Status — a Home Hub widget

A status page. One glance tells you whether your machines and services are fine.

The Hub checks nothing itself. A **collector** (a small script you write and run on your server) does
the checks and sends the results. The Hub keeps the last report in memory and shows it. If reports
stop, a system reads "No report" after 15 minutes. The Hub adds itself to the list (version and uptime).

The page shows problems first, then up to four gauges, then every system by section. There is also a
Home widget. Only the owner sees it, unless the owner grants it to someone.

## Add it to your Hub

[Home Hub](https://github.com/SorrowMmussy/home-hub-open) already has this widget in
`features/hub-status` and builds it by default. To add it to a Hub without it, or to use this repo's
copy:

```sh
cd home-hub-open                      # your Hub checkout
rm -rf features/hub-status            # only if the folder is already there
git clone https://github.com/SorrowMmussy/home-hub-status features/hub-status
HUB_FEATURES="hub-status" docker compose up -d --build   # name every widget you want, space-separated
```

A widget runs with the Hub's rights. Add only code you trust.

## Settings

| Variable | Default | What it does |
|---|---|---|
| `HUB_AGENT_TOKEN` | empty (reports get `503`) | the token the collector sends; make one with `openssl rand -hex 32` |

## Send a report

Every few minutes, `POST /api/status/report` with JSON like this (at most 64 KB):

```json
{
  "source": "collector",
  "generated_at": "2026-01-05T10:00:00Z",
  "components": [
    {"id": "server", "group": "Infrastructure", "name": "Server", "state": "operational",
     "summary": "Up 2 days", "metrics": [{"label": "RAM", "value": "2.5 / 8 GB"}],
     "checked_at": "2026-01-05T09:59:58Z"}
  ]
}
```

```bash
curl -fsS -X POST "http://127.0.0.1:8100/api/status/report" -H "Authorization: Bearer $HUB_AGENT_TOKEN" \
  -H "Content-Type: application/json" --data @report.json
```

`state` is `operational`, `degraded` or `outage`. Times need a time zone. Up to 30 components, up to 8
metrics each. Ids are lower case (`backup`, `web-1`); `hub` is reserved. Each report replaces the last.

## Gauges

A gauge shows when the report has its component id and metric label (the list is `GAUGES` in
[ui/present.ts](ui/present.ts)):

| Gauge | Component id | Metric labels | Example value |
|---|---|---|---|
| Server memory | `server` | starts with `RAM` | `2.5 / 8 GB` |
| Server disk | `storage` | starts with `Disk` | `1.0T / 4.0T` |
| Virtual machine | `vm` | start with `Disk`, `RAM` | `30G/52G (60%)` |
| Weekly quota | `quota` | `All`, `Premium` | `43% · resets Mon 09:00` |

A gauge turns amber at 80% and red at 95%. The weekly quota stays amber.

## Develop

Tests run inside a Hub checkout, like the CI does:

```sh
cd features/hub-status
uv sync
uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run pytest -q
(cd ../../web && pnpm install)        # once: the UI tests use the Hub's packages
../../web/node_modules/.bin/vitest run --root .
```

## Licence

Apache 2.0: see [LICENSE](LICENSE).
