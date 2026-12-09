# hub-morning

Home Hub module: one thing a day. Say what today's one thing is in under 30 seconds, tick it off, and (if you like)
answer "Did you do it?" in the evening.

- **Morning:** type the one thing or tap a suggestion. Up to two extras and a "When?" are optional.
- **Today:** the one thing with a big tick, a "Start 2 minutes" button that saves nothing, and an Inbox and Later list.
  There is also a Home widget.
- **Evening (optional):** Yes, Partly or No, and one line for a win. What was not done goes back to the inbox.
- **History:** the days you showed up, a count that only grows. No streaks, nothing overdue.

Everyone on the Hub has their own mornings. They are never shared, not even with the owner.

## Settings

| Variable | Default | What it does |
|---|---|---|
| `HUB_AGENT_TOKEN` | empty | opens the read-only status route below for a reminder script of your own |

Everything else is in the Settings tab: two reminder ("nudge") times, both off at first. The time zone starts as
Europe/Vilnius; when your device is somewhere else and a nudge is on, Settings offers to switch it.

The Hub does not send reminders itself. A script on a timer can ask whether one is due and send it any way you like:

```bash
curl -s -H "Authorization: Bearer $HUB_AGENT_TOKEN" "http://127.0.0.1:8100/api/morning/agent/status?user=alex"
```

```json
{"date": "2026-01-05", "morning_done": false, "evening_done": false, "mits_total": 0, "mits_done": 0, "streak": 5,
 "nudge_morning": "08:30", "nudge_evening": null, "timezone": "Europe/Vilnius", "user": "alex"}
```

It returns counts and times only, never what you wrote, and `404 nudges_off` for a person with no nudge time.

## Demo data

`scripts/seed_demo.py` fills four weeks of made-up mornings. It only accepts a SQLite file under `/tmp` that already
has a user (`homehub migrate`, then `homehub create-user`):

```bash
HUB_DATABASE_URL=sqlite:////tmp/hub-demo.db uv run python scripts/seed_demo.py
```

## UI and tests

From `features/hub-morning` (install the web packages first: `pnpm install` in `web/`):

```bash
uv run pytest
../../web/node_modules/.bin/vitest run --root .
```
