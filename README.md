# Home Hub

**A small, self-hosted hub for one household: one login, one database, one web app, and modules you
switch on only if you want them.**

![Home with widgets from several modules](docs/home.png)

- **Private by default.** Listens on `127.0.0.1`, `Secure` cookies, only hashes of passwords and
  session tokens are stored. No telemetry.
- **For several people.** Everyone has a private space; people can share one when both agree. The
  first user is the owner and decides who may open which module.
- **Small to run.** One process and one SQLite file. PostgreSQL works through `HUB_DATABASE_URL`.
- **Stack:** FastAPI, SQLAlchemy 2, Alembic, React, TypeScript, Vite, Tailwind.

> Early development. The API and the module contract may change before 1.0.

## Modules

| Folder | What it does | Who may open it | Own repo |
| --- | --- | --- | --- |
| [hub-morning](features/hub-morning) | One thing a day, picked in 30 seconds, with an optional evening check | everyone, own data | [home-hub-morning](https://github.com/SorrowMmussy/home-hub-morning) |
| [hub-fitness](features/hub-fitness) | Meal plans, shopping lists, workouts, weight trend; an optional Telegram bot | everyone, own data | [home-hub-fitness](https://github.com/SorrowMmussy/home-hub-fitness) |
| [hub-gifts](features/hub-gifts) | A private gift planner: Advent calendar and birthdays | everyone, own data | [home-hub-gifts](https://github.com/SorrowMmussy/home-hub-gifts) |
| [hub-tasks](features/hub-tasks) | Roadmaps, tasks and questions that scripts or AI agents write and you answer | owner, or by grant | [home-hub-tasks](https://github.com/SorrowMmussy/home-hub-tasks) |
| [hub-status](features/hub-status) | A status page your own machines report to | owner, or by grant | [home-hub-status](https://github.com/SorrowMmussy/home-hub-status) |
| [hub-trading](features/hub-trading) | Market news and paper trading signals | owner, or by grant | [home-hub-trading](https://github.com/SorrowMmussy/home-hub-trading) |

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
git clone <this repository> home-hub && cd home-hub
docker compose up -d --build                        # all modules; HUB_FEATURES="" for the core alone
docker compose exec hub homehub create-user alice   # asks for a password (12+ characters)
curl http://127.0.0.1:8100/api/health
```

Open <http://127.0.0.1:8100>. Data lives in the volume `hub-data`; to back it up, stop the Hub and
copy the volume. The port is published on `127.0.0.1` only: for other devices put a reverse proxy
with HTTPS in front. Settings: [.env.example](.env.example) and each module's README.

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

`HUB_MODULES_DISABLED=tasks` switches a module off without a rebuild. Invite people from Household
in the app, or with `homehub invite`.

## Add a widget from another repo

Every module above also lives in its own repo, so you can see a complete widget on its own, and
anyone can publish one. To add one, clone it into `features/` and list its folder name:

```sh
git clone https://github.com/SorrowMmussy/home-hub-tasks features/hub-tasks
docker compose build --build-arg HUB_FEATURES="hub-tasks"
```

**A widget is code that runs inside your Hub**, with the same rights as the Hub itself. Only add
widgets you trust, and read them first.

To publish your own: build it as described in [Write a module](#write-a-module), then put the
module folder in a repo of its own. The repos above show the layout, including a CI job that tests
the widget inside the Hub.

## Write a module

A module is a folder in `features/` with a Python package and, if it has screens, `ui/index.tsx`.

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
- A module that fails to load is logged and skipped; the Hub keeps running.
- UI comes from the kit: [web/sdk/README.md](web/sdk/README.md), and `/kit` in the running app.
- `homehub.testing.isolation` walks every route of a module with two people and fails if one can
  see or change the other's data. `features/hub-morning/tests/test_isolation.py` shows how.
- `hub-status` is the smallest complete example; `hub-morning` is one with tables.

## Develop

See [CONTRIBUTING.md](CONTRIBUTING.md). Security problems: [SECURITY.md](SECURITY.md).

## Licences

Code: [Apache License 2.0](LICENSE). The exercise pictures in hub-fitness are CC BY-SA 4.0. Fonts,
icons and colours by others: [THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md).
