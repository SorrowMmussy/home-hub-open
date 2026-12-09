# hub-tasks

Home Hub module: your scripts and AI agents report here, and you answer them in one place.

- **Needs you:** every question that waits for your answer, with options, steps or free text.
- **Roadmaps:** how far each project is (milestones, parts, items), what blocks it and what comes next.
- **Agent tasks:** what is running now and the last 10 finished tasks.

Only the owner sees it, unless the owner grants it to another person. Nothing polls; press Refresh.

## Settings

| Variable | Default | What it does |
|---|---|---|
| `HUB_AGENT_TOKEN` | empty (writes are refused) | the token scripts send (`Authorization: Bearer ...`); make one with `openssl rand -hex 32` |
| `HUB_URL` | `http://127.0.0.1:8100` | the Hub address, for the commands below |

## A roadmap

Each project keeps a `roadmap.yaml`. A longer one is in [docs/roadmap-example.yaml](docs/roadmap-example.yaml).

```yaml
project: garden-robot        # slug: a-z, 0-9 and dashes
name: Garden robot
next: Calibrate the flow sensor
milestones:
  - code: M0
    name: Platform
    exit: The robot drives a full lap on its own
    parts:
      - key: navigation
        name: Navigation
        items:
          - {key: AC-01, title: Follows the bed map, done: 2026-01-20}
          - {key: AC-02, title: Returns to the dock}
      - name: Schedule       # its key is then "schedule"
        needs: [navigation]  # must be done first
        status: stuck        # idle, in_progress, stuck or done; left out: worked out from the items
        waiting_on: The watering plan
```

```bash
python -m homehub_tasks roadmap sync roadmap.yaml      # safe to repeat; --dry-run only checks the file
python -m homehub_tasks roadmap tick garden-robot AC-02
python -m homehub_tasks roadmap part garden-robot navigation --status done --proof "14 tests pass"
python -m homehub_tasks roadmap ask garden-robot tank --question "Which tank?" --option "20 l" --option "40 l" \
  --meanwhile "Runs on the test tank"
python -m homehub_tasks roadmap answers --mark-seen    # your answers, one JSON per line
```

A finished part and a met milestone need proof (a line of text or a screenshot). An item that leaves the file is kept
as "dropped"; live state changes only when the file or a command says so.

## API

- `POST /api/agent/tasks` and `PATCH /api/agent/tasks/{id}`: the task log. Status: `queued`, `doing`, `done`, `failed`.
- `/api/agent/tasks/roadmaps`: everything the command line does.
- `PUT /api/tasks/chats/{id}`: an AI chat reports its title and what it waits on (`waiting_on`); chat links must be
  `https://claude.ai/...`. A script of your own reads `GET /api/tasks/chats/answers` and passes the answer on.

## UI and tests

In `features/hub-tasks`: `uv run pytest`, and `../../web/node_modules/.bin/vitest run --root .` (run `pnpm install` in
`web/` first).
