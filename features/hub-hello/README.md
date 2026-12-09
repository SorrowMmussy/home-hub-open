# Hello — a Home Hub widget

The starter widget: copy it to build your own. Each person keeps a short list of notes.

It shows every part a widget needs, once: a server part, one table, one page, one Home widget, tests
and CI. Nothing more.

## What is inside

| Part | File | What it shows |
|---|---|---|
| Entry point | [pyproject.toml](pyproject.toml) | how the Hub finds the widget (`homehub.modules`) |
| `register()` | [src/homehub_hello/\_\_init\_\_.py](src/homehub_hello/__init__.py) | who may open it, its routes, its migrations, the purge hook |
| Table | [src/homehub_hello/models.py](src/homehub_hello/models.py) | one table per person, kept apart by the Hub |
| Routes | [src/homehub_hello/router.py](src/homehub_hello/router.py) | `GET` and `POST /api/hello` for the signed-in person |
| Migration | [src/homehub_hello/migrations/versions/0001_hello_initial.py](src/homehub_hello/migrations/versions/0001_hello_initial.py) | creates the table (Alembic branch `hello`) |
| UI | [ui/index.tsx](ui/index.tsx) | the menu item, the page and the Home widget |
| Server tests | [tests/test_hello.py](tests/test_hello.py) | register, two people stay apart, purge |
| UI test | [ui/hello.test.tsx](ui/hello.test.tsx) | the page lists and adds notes |
| CI | [.github/workflows/ci.yml](.github/workflows/ci.yml) | tests the widget inside a fresh Hub |

## Add it to your Hub

[Home Hub](https://github.com/SorrowMmussy/home-hub-open) already has this widget in
`features/hub-hello`, but does not build it by default: name it in `HUB_FEATURES`. To add it to a Hub
without it, or to use this repo's copy:

```sh
cd home-hub-open                      # your Hub checkout
rm -rf features/hub-hello             # only if the folder is already there
git clone https://github.com/SorrowMmussy/home-hub-widget-template features/hub-hello
HUB_FEATURES="hub-morning hub-hello" docker compose up -d --build   # name every widget you want
```

A widget runs with the Hub's rights. Add only code you trust.

## Make it yours

1. On GitHub, press **Use this template** to make your own repo. Clone it into your Hub as
   `features/hub-<name>`, for example `features/hub-plants`.
2. Rename `hello` to your name in these places (`grep -rn hello .` finds them all):
   - [pyproject.toml](pyproject.toml): `name`, the entry point and `module-name`;
   - the folder `src/homehub_hello` and every `homehub_hello` import;
   - the table `hello_note`, the migration's `revision` and `branch_labels`;
   - the API path `/api/hello` (server, [tests/conftest.py](tests/conftest.py), [ui/api.ts](ui/api.ts));
   - `id`, the menu item and the route in [ui/index.tsx](ui/index.tsx), `SCOPE` in
     [tests/test_design_check.py](tests/test_design_check.py), and `hub-hello` in
     [.github/workflows/ci.yml](.github/workflows/ci.yml).
3. Run `uv lock`, then the tests below.
4. Name your folder in `HUB_FEATURES` and rebuild the Hub.

The rules every widget follows (entry point, spaces, migrations, the UI kit) are in
[Write a module](https://github.com/SorrowMmussy/home-hub-open#write-a-module).

## Develop

Tests run inside a Hub checkout, like the CI does:

```sh
cd features/hub-hello
uv sync
uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run pytest -q
(cd ../../web && pnpm install)        # once: the UI tests use the Hub's packages
../../web/node_modules/.bin/vitest run --root .
```

## Licence

Apache 2.0: see [LICENSE](LICENSE).
