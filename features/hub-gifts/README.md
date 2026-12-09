# Gifts — a Home Hub widget

A private gift planner for each person in the household. Only you see your plans. The people the
gifts are for see nothing.

![Gifts: upcoming birthdays](https://github.com/SorrowMmussy/home-hub-open/raw/main/docs/gifts.png)

- **Calendars:** an Advent calendar (or any 1 to 31 days) for one person, one gift a day. It says what
  to give today, what to buy now and what to wrap tonight. Shopping list, idea bank and budget included.
- **Birthdays:** people sorted by how soon their birthday is, with one "gift bought" tick a year. A
  star shows someone on Home earlier.
- Two Home widgets: today's gift and the next birthdays.

A gift moves along `idea`, `to_buy`, `ordered`, `arrived`, `wrapped`, `given`. The buy-by date is 2
days before for a shop and 7 for an online order, unless you set your own. A day counts as given once
its date begins. Drag a day onto another to swap them. Photos lose their location data and only you
see them.

## Add it to your Hub

[Home Hub](https://github.com/SorrowMmussy/home-hub-open) already has this widget in
`features/hub-gifts` and builds it by default. To add it to a Hub without it, or to use this repo's
copy:

```sh
cd home-hub-open                      # your Hub checkout
rm -rf features/hub-gifts             # only if the folder is already there
git clone https://github.com/SorrowMmussy/home-hub-gifts features/hub-gifts
HUB_FEATURES="hub-gifts" docker compose up -d --build   # name every widget you want, space-separated
```

A widget runs with the Hub's rights. Add only code you trust.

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

## Develop

Tests run inside a Hub checkout, like the CI does:

```sh
cd features/hub-gifts
uv sync
uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run pytest -q
(cd ../../web && pnpm install)        # once: the UI tests use the Hub's packages
../../web/node_modules/.bin/vitest run --root .
```

## Licence

Apache 2.0: see [LICENSE](LICENSE).
