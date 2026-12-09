# Fitness — a Home Hub widget

Workouts, meal plans, shopping lists and a weight trend, with an optional Telegram bot.

![Fitness: today's meals and workout](https://github.com/SorrowMmussy/home-hub-open/raw/main/docs/fitness.png)

The catalog uses Lithuanian shops and shelf names. The engine, the services and the web API are
deterministic and offline: no keys, no network. The optional Telegram bot runs in its own process and
is the only part that goes online.

**The numbers are general guidance, not medical advice.** Prices are rough estimates; your own prices
override them.

- **Targets:** daily kcal and macros (Mifflin-St Jeor, activity, goal pace, safety limits).
- **Meals:** a week from 102 easy recipes that aims at your targets and your food budget, with
  leftovers, locks, swaps, regenerate and undo.
- **Shopping:** whole packs in walking order, a price comparison between shops, offline ticks.
- **Workouts:** a program from your days, equipment and level; set logging, progression, records.
- **Progress:** weight trend, training volume per muscle, effort and a kcal suggestion you confirm.
- **Watch files:** a `.fit` file next to its session. Totals only; the file and places are not kept.

## Add it to your Hub

[Home Hub](https://github.com/SorrowMmussy/home-hub-open) already has this widget in
`features/hub-fitness` and builds it by default. To add it to a Hub without it, or to use this repo's
copy:

```sh
cd home-hub-open                      # your Hub checkout
rm -rf features/hub-fitness           # only if the folder is already there
git clone https://github.com/SorrowMmussy/home-hub-fitness features/hub-fitness
HUB_FEATURES="hub-fitness" docker compose up -d --build   # name every widget you want, space-separated
```

A widget runs with the Hub's rights. Add only code you trust.

## Settings

All are optional. The database comes from the Hub (`HUB_DATABASE_URL`).

| Variable | Default | What it does |
|---|---|---|
| `HUB_FITNESS_TZ` | `Europe/Vilnius` | "today" and week boundaries |
| `HUB_FITNESS_DATA_DIR` | `/data/fitness` | member files (sealed photos) |
| `HUB_FITNESS_DATA_KEY_FILE` | `/run/secrets/fitness-data-key` | seals journal notes, photos and mail addresses (`openssl rand -base64 32`) |
| `HUB_FITNESS_BOT_TOKEN_FILE` | `/run/secrets/fitness-bot-token` | the bot's token from BotFather |
| `HUB_FITNESS_PREVIEW` | `on` | tomorrow's workout, for members who opted in |
| `HUB_FITNESS_LINKCHECK` | `off` | weekly check of the video links |
| `HUB_FITNESS_MAIL` | `off` | `smtp`: previews by email (`_HOST`, `_USER`, `_FROM`, `_PASSWORD_FILE`) |
| `HUB_FITNESS_GARMIN` | `off` | `personal`: one member's sessions and nights, with that person's own Garmin key |
| `HUB_FITNESS_PRICE_IMPORT` | `off` | weekly price check of the product pages linked in the catalog (none are shipped); check the shop's terms first |

[src/homehub_fitness/config.py](src/homehub_fitness/config.py) describes every setting.

## Command line

```bash
uv run python -m homehub_fitness validate-catalog
uv run python -m homehub_fitness seed-demo --username demo       # a made-up month of data
uv run python -m homehub_fitness members set-owner --username U  # who runs the Telegram group
uv run python -m homehub_fitness bot run                         # the bot; needs the token and the data key
```

## Develop

Tests run inside a Hub checkout, like the CI does. The UI has its own folder, `ui/`:

```sh
cd features/hub-fitness
uv sync
uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run pytest -q
(cd ../../web && pnpm install)        # once: the UI tests use the Hub's packages
../../web/node_modules/.bin/tsc --noEmit -p ui/tsconfig.json
cd ui && HOMEHUB_CORE="$(cd ../../.. && pwd)" ../../../web/node_modules/.bin/vitest run --root .
```

## Licence

The code is Apache 2.0: see [LICENSE](LICENSE). The exercise pictures are changed line drawings from
Workout Guide (Bryl Lim) and Everkinetic, under CC BY-SA 4.0: see
[the media licence](src/homehub_fitness/catalog/media/LICENSE) and
[ATTRIBUTION.json](src/homehub_fitness/catalog/media/ATTRIBUTION.json).
[scripts/vendor_media.py](scripts/vendor_media.py) made them from the upstream drawings.
