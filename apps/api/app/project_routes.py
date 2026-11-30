import logging
import os
import uuid
from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy.orm import Session
from app.database import get_db
from app.models import Project, Task
from app.schemas import ProjectCreate, ProjectRead, TaskCreate, TaskRead, TaskUpdate
from app.storage import create_project_prefixes, delete_project_prefixes, get_s3_client

logger = logging.getLogger(__name__)
router = APIRouter()

@router.post(
    "/api/v1/projects",
    response_model=ProjectRead,
    status_code=201,
)
def create_project(
    payload: ProjectCreate,
    db: Session = Depends(get_db),
):
    project = Project(
        name=payload.name,
        description=payload.description,
    )

    s3 = None
    project_flushed = False

    try:
        db.add(project)
        db.flush()
        project_flushed = True

        s3 = get_s3_client()
        bucket = os.environ["S3_BUCKET"]

        create_project_prefixes(
            s3=s3,
            bucket=bucket,
            project_id=str(project.id),
        )

        db.commit()
        db.refresh(project)

        return project

    except Exception as exc:
        db.rollback()

        if s3 is not None and project_flushed:
            try:
                delete_project_prefixes(
                    s3=s3,
                    bucket=os.environ["S3_BUCKET"],
                    project_id=str(project.id),
                )
            except Exception:
                pass

        raise HTTPException(
            status_code=503,
            detail="Project creation failed. Check database and RustFS.",
        ) from exc

@router.get(
    "/api/v1/projects",
    response_model=list[ProjectRead],
)
def list_projects(db: Session = Depends(get_db)):
    return db.query(Project).order_by(
        Project.created_at.desc()
    ).all()

@router.post(
    "/api/v1/projects/{project_id}/tasks",
    response_model=TaskRead,
    status_code=201,
)
def create_task(
    project_id: uuid.UUID,
    payload: TaskCreate,
    db: Session = Depends(get_db),
):
    project = db.get(Project, project_id)

    if project is None:
        raise HTTPException(
            status_code=404,
            detail="Project not found",
        )

    task = Task(
        project_id=project_id,
        title=payload.title,
        description=payload.description,
    )

    db.add(task)
    db.commit()
    db.refresh(task)

    return task

@router.get(
    "/api/v1/projects/{project_id}/tasks",
    response_model=list[TaskRead],
)
def list_project_tasks(
    project_id: uuid.UUID,
    db: Session = Depends(get_db),
):
    project = db.get(Project, project_id)

    if project is None:
        raise HTTPException(
            status_code=404,
            detail="Project not found",
        )

    return db.query(Task).filter(
        Task.project_id == project_id
    ).order_by(
        Task.created_at.desc()
    ).all()

@router.get(
    "/api/v1/tasks/{task_id}",
    response_model=TaskRead,
)
def get_task(
    task_id: uuid.UUID,
    db: Session = Depends(get_db),
):
    task = db.get(Task, task_id)

    if task is None:
        raise HTTPException(
            status_code=404,
            detail="Task not found",
        )

    return task

@router.patch(
    "/api/v1/tasks/{task_id}",
    response_model=TaskRead,
)
def update_task(
    task_id: uuid.UUID,
    payload: TaskUpdate,
    db: Session = Depends(get_db),
):
    task = db.get(Task, task_id)

    if task is None:
        raise HTTPException(
            status_code=404,
            detail="Task not found",
        )

    updates = payload.model_dump(exclude_unset=True)

    if not updates:
        raise HTTPException(
            status_code=400,
            detail="No update data provided",
        )

    if "title" in updates and updates["title"] is None:
        raise HTTPException(
            status_code=422,
            detail="Task title cannot be null",
        )

    if "status" in updates and updates["status"] is None:
        raise HTTPException(
            status_code=422,
            detail="Task status cannot be null",
        )

    for field, value in updates.items():
        setattr(task, field, value)

    db.commit()
    db.refresh(task)

    return task

@router.delete(
    "/api/v1/tasks/{task_id}",
    status_code=204,
    response_class=Response,
)
def delete_task(
    task_id: uuid.UUID,
    db: Session = Depends(get_db),
):
    task = db.get(Task, task_id)

    if task is None:
        raise HTTPException(
            status_code=404,
            detail="Task not found",
        )

    db.delete(task)
    db.commit()

    return Response(status_code=204)
