# hub-fitness

Workouts, meal plans and shopping lists for Home Hub. The catalog uses Lithuanian shops and shelf
names. The engine, the services and the web API are deterministic and offline: no keys, no network.
An optional Telegram bot, in its own process, is the only part that goes online.

## What it does
- **Targets:** daily kcal and macros (Mifflin-St Jeor, activity, goal pace, safety limits).
- **Meals:** a week from 102 easy recipes that aims at your targets and your food budget, with
  leftovers, locks, swaps, regenerate and undo.
- **Shopping:** whole packs in walking order, a price comparison between shops, offline ticks.
- **Workouts:** a program from your days, equipment and level; set logging, progression, records.
- **Progress:** weight trend, training volume per muscle, effort and a kcal suggestion you confirm.
- **Watch files:** a `.fit` file next to its session. Totals only; the file and places are not kept.

Prices are rough estimates; your own prices override them. The numbers are general guidance, not
medical advice.

## Settings
All are optional. The database comes from the core (`HUB_DATABASE_URL`).

| Variable | Default | Purpose |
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

`src/homehub_fitness/config.py` describes every setting.

## Command line
```bash
uv run python -m homehub_fitness validate-catalog
uv run python -m homehub_fitness seed-demo --username demo       # a synthetic month of data
uv run python -m homehub_fitness members set-owner --username U  # who runs the Telegram group
uv run python -m homehub_fitness bot run                         # the bot; needs the token and the data key
```

## Tests
From `features/hub-fitness` (first run `pnpm install` in the repo's `web/`):
```bash
uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run pytest -q
../../web/node_modules/.bin/tsc --noEmit -p ui/tsconfig.json
cd ui && HOMEHUB_CORE="$(cd ../../.. && pwd)" ../../../web/node_modules/.bin/vitest run --root .
```

## Licences
The code is Apache-2.0. The exercise pictures are changed line drawings from Workout Guide (Bryl Lim)
and Everkinetic, under CC BY-SA 4.0: see `src/homehub_fitness/catalog/media/LICENSE` and
`ATTRIBUTION.json` there. `scripts/vendor_media.py` made them from the upstream drawings.
