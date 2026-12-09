# Home Hub

**A small, self-hosted hub for one household: one login, one database, one web app, and widgets you
switch on only if you want them.**

![Home with widgets from several modules](docs/home.png)

- **Private by default.** Listens on `127.0.0.1`, `Secure` cookies, only hashes of passwords and
  session tokens are stored. No telemetry.
- **For several people.** Everyone has a private space; people can share one when both agree. The
  first user is the owner and decides who may open which widget.
- **Small to run.** One process and one SQLite file. PostgreSQL works through `HUB_DATABASE_URL`.
- **Plug-in widgets.** Each widget is a folder in `features/` and also a repo of its own. Anyone can
  write one.
- **Stack:** FastAPI, SQLAlchemy 2, Alembic, React, TypeScript, Vite, Tailwind.

> Early development. The API and the widget contract may change before 1.0.

## Widgets

| Folder | What it does | Who may open it | Own repo |
| --- | --- | --- | --- |
| [hub-morning](features/hub-morning) | One thing a day, picked in 30 seconds, with an optional evening check | everyone, own data | [home-hub-morning](https://github.com/SorrowMmussy/home-hub-morning) |
| [hub-fitness](features/hub-fitness) | Meal plans, shopping lists, workouts, weight trend; an optional Telegram bot | everyone, own data | [home-hub-fitness](https://github.com/SorrowMmussy/home-hub-fitness) |
| [hub-gifts](features/hub-gifts) | A private gift planner: Advent calendar and birthdays | everyone, own data | [home-hub-gifts](https://github.com/SorrowMmussy/home-hub-gifts) |
| [hub-tasks](features/hub-tasks) | Roadmaps, tasks and questions that scripts or AI agents write and you answer | owner, or by grant | [home-hub-tasks](https://github.com/SorrowMmussy/home-hub-tasks) |
| [hub-status](features/hub-status) | A status page your own machines report to | owner, or by grant | [home-hub-status](https://github.com/SorrowMmussy/home-hub-status) |
| [hub-trading](features/hub-trading) | Market news and paper trading signals | owner, or by grant | [home-hub-trading](https://github.com/SorrowMmussy/home-hub-trading) |
| [hub-hello](features/hub-hello) | The starter widget to copy: short notes for each person | everyone, own data | [home-hub-widget-template](https://github.com/SorrowMmussy/home-hub-widget-template) |

**Trading is paper only.** It places no orders and is **not financial advice**. Fitness numbers are
general guidance, not medical advice.

<p>
<img src="docs/morning.png" width="32%" alt="Morning: today's one thing">
<img src="docs/fitness.png" width="32%" alt="Fitness: today's meals and workout">
<img src="docs/gifts.png" width="32%" alt="Gifts: upcoming birthdays">
</p>

The pictures show made-up demo data.

## Quick start (Docker)

```bash
git clone https://github.com/SorrowMmussy/home-hub-open home-hub && cd home-hub
docker compose up -d --build                        # the six widgets; HUB_FEATURES="" for the core alone
docker compose exec hub homehub create-user alice   # asks for a password (12+ characters)
curl http://127.0.0.1:8100/api/health
```

Open <http://127.0.0.1:8100>. Data lives in the volume `hub-data`. To back it up, stop the Hub and
copy the volume. The port is published on `127.0.0.1` only: for other devices, put a reverse proxy
with HTTPS in front. Settings: [.env.example](.env.example) and each widget's README.

`HUB_FEATURES` picks the widgets: folder names, space-separated. Left unset, `docker compose` builds
every widget above except `hub-hello`. Set it in the shell or in `.env`:

```bash
HUB_FEATURES="hub-morning hub-tasks" docker compose up -d --build
```

## Without Docker

Needs [uv](https://docs.astral.sh/uv/), Python 3.12, Node 24 and pnpm.

```bash
export HUB_FEATURES="hub-morning hub-tasks"
(cd web && pnpm install && pnpm build)
uv sync
for f in $HUB_FEATURES; do uv pip install "./features/$f"; done
uv run --no-sync homehub migrate
uv run --no-sync homehub create-user alice
uv run --no-sync homehub serve                      # http://127.0.0.1:8100
```

`HUB_MODULES_DISABLED=tasks` switches a widget off without a rebuild. Invite people from Household
in the app, or with `homehub invite`.

## Add a widget from another repo

1. Clone the widget into `features/`, in the folder its README names:
   `git clone https://github.com/someone/home-hub-plants features/hub-plants`
2. Add the folder to `HUB_FEATURES` and rebuild (above).

The Hub finds the server part through the `homehub.modules` entry point and builds the UI from
`ui/index.tsx`. New tables are created on start (`homehub migrate`).

**A widget is code that runs inside your Hub, with the same rights as the Hub itself.** It can read
every person's data and anything the Hub can reach. Only add widgets you trust, and read them first.

## Make your own widget

Start from [home-hub-widget-template](https://github.com/SorrowMmussy/home-hub-widget-template) (the
same code as [features/hub-hello](features/hub-hello)). It is the smallest complete widget: one table,
one page, one Home widget, tests and a CI job that tests it inside a fresh Hub.

1. Press **Use this template** on GitHub, then clone your repo into `features/hub-<name>`.
2. Rename `hello` as its README says, run `uv lock` and the tests.
3. Add `hub-<name>` to `HUB_FEATURES` and rebuild.

Publish it as a repo of its own, and give it the GitHub topic `home-hub-widget` so others find it.

## Write a module

A widget is a Hub module: a folder in `features/` with a Python package and, if it has screens,
`ui/index.tsx`.

```toml
# pyproject.toml
[project.entry-points."homehub.modules"]
notes = "homehub_notes:register"
```

```python
from pathlib import Path

from fastapi import APIRouter, FastAPI
from homehub.core.deps import CurrentUser
from homehub.modules import ModuleContext, ModuleSpec


def register(app: FastAPI, ctx: ModuleContext) -> Path | None:
    ctx.declare(ModuleSpec(access="all"))  # say nothing and only the owner may open it
    router = APIRouter(prefix="/api/notes")

    @router.get("/hello")
    def hello(user: CurrentUser) -> dict[str, str]:
        return {"hello": user.username}

    app.include_router(router)
    return None  # or the folder with the module's Alembic migrations
```

```tsx
// ui/index.tsx
import { Page, Sheet, useApi, type FeatureModule } from '@homehub/sdk'

function Notes() {
  const { data } = useApi<{ hello: string }>('/api/notes/hello')
  return <Page title="Notes"><Sheet>{data?.hello}</Sheet></Page>
}

const feature: FeatureModule = {
  id: 'notes', // the same as the entry point name
  name: 'Notes',
  nav: [{ label: 'Notes', path: '/notes', icon: 'book' }],
  routes: [{ path: '/notes', component: Notes }],
}
export default feature
```

- Prefix tables with the module name. The first migration has `down_revision = None` and
  `branch_labels = ("notes",)`.
- Data kept per person: the models inherit `SpaceScoped`, the router uses `personal_scope` (or
  `space_scope` for shared spaces), and `ModuleSpec` says `spaces="personal"` (or `"shared"`) with a
  `purge_space` hook. Without that hook the Hub refuses every purge.
- A module that fails to load is logged and skipped; the Hub keeps running.
- UI comes from the kit: [web/sdk/README.md](web/sdk/README.md), and `/kit` in the running app.
- `homehub.testing.isolation` walks every route of a module with two people and fails if one can
  see or change the other's data. [features/hub-hello/tests/test_hello.py](features/hub-hello/tests/test_hello.py)
  shows how.
- `hub-hello` is the smallest complete example; `hub-morning` is a bigger one with several tables.

## Develop

See [CONTRIBUTING.md](CONTRIBUTING.md). Security problems: [SECURITY.md](SECURITY.md).

CI also runs `python3 scripts/check-readmes.py`. Every folder in `features/` needs a README with the
widget headings (`# <Name> — a Home Hub widget`, `## Add it to your Hub`, `## Develop`,
`## Licence`), and the table above must list it. Links in a widget README must work both here and in
the widget's own repo: relative inside its folder, full GitHub URLs for anything else.

## Licences

Code: [Apache License 2.0](LICENSE). The exercise pictures in hub-fitness are CC BY-SA 4.0. Fonts,
icons and colours by others: [THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md).
