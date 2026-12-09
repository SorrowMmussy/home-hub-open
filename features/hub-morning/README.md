# Morning — a Home Hub widget

One thing a day. Pick today's one thing in under 30 seconds, tick it off, and (if you like) answer
"Did you do it?" in the evening.

![Morning: today's one thing](https://github.com/SorrowMmussy/home-hub-open/raw/main/docs/morning.png)

- **Morning:** type the one thing or tap a suggestion. Up to two extras and a "When?" are optional.
- **Today:** the one thing with a big tick, a "Start 2 minutes" button that saves nothing, and an
  Inbox and a Later list. There is also a Home widget.
- **Evening (optional):** Yes, Partly or No, and one line for a win. What was not done goes back to
  the inbox.
- **History:** the days you showed up, a count that only grows. No streaks, nothing overdue.

Everyone on the Hub has their own mornings. They are never shared, not even with the owner.

## Add it to your Hub

[Home Hub](https://github.com/SorrowMmussy/home-hub-open) already has this widget in
`features/hub-morning` and builds it by default. To add it to a Hub without it, or to use this repo's
copy:

```sh
cd home-hub-open                      # your Hub checkout
rm -rf features/hub-morning           # only if the folder is already there
git clone https://github.com/SorrowMmussy/home-hub-morning features/hub-morning
HUB_FEATURES="hub-morning" docker compose up -d --build   # name every widget you want, space-separated
```

A widget runs with the Hub's rights. Add only code you trust.

## Settings

| Variable | Default | What it does |
|---|---|---|
| `HUB_AGENT_TOKEN` | empty | opens the read-only status route below to a reminder script of your own |

The rest is in the Settings tab: two reminder ("nudge") times, both off at first. The time zone starts
as Europe/Vilnius. When your device is elsewhere and a nudge is on, Settings offers to switch it.

## Reminders

The Hub sends no reminders itself. A script on a timer can ask whether one is due and send it any way
you like:

```bash
curl -s -H "Authorization: Bearer $HUB_AGENT_TOKEN" "http://127.0.0.1:8100/api/morning/agent/status?user=alex"
```

```json
{"date": "2026-01-05", "morning_done": false, "evening_done": false, "mits_total": 0, "mits_done": 0, "streak": 5,
 "nudge_morning": "08:30", "nudge_evening": null, "timezone": "Europe/Vilnius", "user": "alex"}
```

It returns counts and times only, never what you wrote. A person with no nudge time gets
`404 nudges_off`.

## Demo data

[scripts/seed_demo.py](scripts/seed_demo.py) fills four weeks of made-up mornings. It only takes a
SQLite file under `/tmp` that already has a user (`homehub migrate`, then `homehub create-user`):

```bash
HUB_DATABASE_URL=sqlite:////tmp/hub-demo.db uv run python scripts/seed_demo.py
```

## Develop

Tests run inside a Hub checkout, like the CI does:

```sh
cd features/hub-morning
uv sync
uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run pytest -q
(cd ../../web && pnpm install)        # once: the UI tests use the Hub's packages
../../web/node_modules/.bin/vitest run --root .
```

## Licence

Apache 2.0: see [LICENSE](LICENSE).
