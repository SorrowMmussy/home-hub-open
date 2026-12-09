"""``/api/agent/tasks``: list for signed-in users, writes for the agent (bearer token)."""

from fastapi import APIRouter, Depends, HTTPException, status
from homehub.core.deps import CurrentUser, DbSession
from homehub.core.security import utcnow
from sqlalchemy import select
from sqlalchemy.orm import Session

from homehub_tasks.auth import require_agent_token
from homehub_tasks.models import HISTORY_LIMIT, Task
from homehub_tasks.schemas import TaskCreate, TaskOut, TaskUpdate

router = APIRouter(prefix="/api/agent/tasks", tags=["tasks"])

_NEWEST_FIRST = (Task.updated_at.desc(), Task.id.desc())


def list_tasks(db: Session) -> list[Task]:
    """All 'doing' tasks, then the last 10 done or failed ones, newest first."""
    doing = db.scalars(select(Task).where(Task.status == "doing").order_by(*_NEWEST_FIRST))
    finished = db.scalars(
        select(Task)
        .where(Task.status.in_(("done", "failed")))
        .order_by(*_NEWEST_FIRST)
        .limit(HISTORY_LIMIT)
    )
    return [*doing, *finished]


@router.get("", response_model=list[TaskOut])
def get_tasks(_user: CurrentUser, db: DbSession) -> list[Task]:
    return list_tasks(db)


@router.post(
    "",
    response_model=TaskOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_agent_token)],
)
def create_task(body: TaskCreate, db: DbSession) -> Task:
    now = utcnow()
    task = Task(**body.model_dump(), created_at=now, updated_at=now)
    db.add(task)
    db.commit()
    return task


@router.patch("/{task_id}", response_model=TaskOut, dependencies=[Depends(require_agent_token)])
def update_task(task_id: int, body: TaskUpdate, db: DbSession) -> Task:
    task = db.get(Task, task_id)
    if task is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "task not found")
    for field in body.model_fields_set:
        setattr(task, field, getattr(body, field))
    task.updated_at = utcnow()
    db.commit()
    return task
