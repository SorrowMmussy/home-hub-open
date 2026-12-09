# hub-gifts

Home Hub module: a private gift planner for each person in the household. Only you see your plans; the people the
gifts are for see nothing.

- **Calendars:** an Advent calendar (or any 1 to 31 days) for one person, one gift a day. It says what to give today,
  what to buy now and what to wrap tonight. Shopping list, idea bank and budget included.
- **Birthdays:** people sorted by how soon their birthday is, with one "gift bought" tick a year. A star shows
  someone on Home earlier.
- Two Home widgets: today's gift and the next birthdays.

A gift moves along `idea`, `to_buy`, `ordered`, `arrived`, `wrapped`, `given`. The buy-by date is 2 days before for a
shop and 7 for an online order, unless you set your own. A day counts as given once its date begins. Drag a day onto
another to swap them. Photos lose their location data and are shown only to you.

## Settings

| Variable | Default | What it does |
|---|---|---|
| `GIFTS_DATA_DIR` | `gifts/` next to the SQLite file | where photos are stored |
| `GIFTS_MAX_PHOTOS_PER_CALENDAR` | `60` | photo limit |
| `GIFTS_MAX_CALENDARS_PER_USER` | `20` | calendar limit |
| `GIFTS_FAKE_TODAY` | empty | tests and demos: a pretend date such as `2026-12-03T18:00`; works only with `HUB_ENV` set to `dev`, `test` or `staging` |

## Demo data

Made-up gifts and birthdays in a throwaway database under `/tmp`, meant to be seen on 3 December:

```bash
export HUB_DATABASE_URL=sqlite:////tmp/gifts-demo/hub.db
uv run python scripts/seed_demo.py
HUB_ENV=dev GIFTS_FAKE_TODAY=2026-12-03T18:00 HUB_COOKIE_SECURE=false \
  HUB_WEB_DIST=../../web/dist uv run homehub serve      # build the web app first: pnpm build in web/
```

Log in as `alex` with `demo-password`.

## UI and tests

From `features/hub-gifts` (install the web packages first: `pnpm install` in `web/`):

```bash
uv run pytest
../../web/node_modules/.bin/vitest run --root .
```
