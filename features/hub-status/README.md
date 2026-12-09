# hub-status

Home Hub module: a status page. One glance tells you whether your machines and services are fine.

The Hub does not check anything itself. A **collector** (a small script you write and run on your server) does the
checks and pushes the results; the Hub stores the last report in memory and shows it. If reports stop, a system reads
"No report" after 15 minutes. The Hub adds itself to the list (version and uptime).

The page shows problems first, then up to four key gauges, then every system grouped by section. There is also a
Home widget. Only the owner sees the page, unless the owner grants it to another person.

## Settings

| Variable | Default | What it does |
|---|---|---|
| `HUB_AGENT_TOKEN` | empty (reports get `503`) | the token the collector sends; make one with `openssl rand -hex 32` |

## Sending a report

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

`state` is `operational`, `degraded` or `outage`. Times need a time zone. Up to 30 components with up to 8 metrics
each; ids are lower case (`backup`, `web-1`) and `hub` is reserved. Each report replaces the one before.

## Gauges

A gauge shows when the report has its component id and metric label (the list is `GAUGES` in `ui/present.ts`):

| Gauge | Component id | Metric labels | Example value |
|---|---|---|---|
| Server memory | `server` | starts with `RAM` | `2.5 / 8 GB` |
| Server disk | `storage` | starts with `Disk` | `1.0T / 4.0T` |
| Virtual machine | `vm` | start with `Disk`, `RAM` | `30G/52G (60%)` |
| Weekly quota | `quota` | `All`, `Premium` | `43% · resets Mon 09:00` |

A gauge turns amber at 80% and red at 95%; the weekly quota stays amber.

## UI and tests

In `features/hub-status`: `uv run pytest`, and `../../web/node_modules/.bin/vitest run --root .` (run `pnpm install` in
`web/` first).
