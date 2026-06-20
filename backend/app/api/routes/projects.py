from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from pydantic import BaseModel
from app.core.database import get_db
from app.models.project import Project, AgentTask, SEOAudit, KeywordRanking, ActivityLog, GeneratedContent

router = APIRouter(prefix="/projects", tags=["projects"])


class ProjectCreate(BaseModel):
    name: str
    website_url: str
    business_type: str
    city: str
    areas: list[str] = []
    keywords: list[str] = []
    gbp_info: dict = {}


class ProjectUpdate(BaseModel):
    name: str | None = None
    keywords: list[str] | None = None
    areas: list[str] | None = None
    gbp_info: dict | None = None
    status: str | None = None


@router.post("/")
async def create_project(data: ProjectCreate, db: AsyncSession = Depends(get_db)):
    project = Project(**data.model_dump())
    db.add(project)
    await db.commit()
    await db.refresh(project)
    return project


@router.get("/")
async def list_projects(db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Project).order_by(Project.created_at.desc()))
    return result.scalars().all()


@router.get("/{project_id}")
async def get_project(project_id: int, db: AsyncSession = Depends(get_db)):
    project = await db.get(Project, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    return project


@router.patch("/{project_id}")
async def update_project(project_id: int, data: ProjectUpdate, db: AsyncSession = Depends(get_db)):
    project = await db.get(Project, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    for field, value in data.model_dump(exclude_none=True).items():
        setattr(project, field, value)
    await db.commit()
    await db.refresh(project)
    return project


@router.delete("/{project_id}")
async def delete_project(project_id: int, db: AsyncSession = Depends(get_db)):
    project = await db.get(Project, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    await db.delete(project)
    await db.commit()
    return {"deleted": True}


@router.get("/{project_id}/tasks")
async def get_tasks(project_id: int, db: AsyncSession = Depends(get_db)):
    result = await db.execute(
        select(AgentTask)
        .where(AgentTask.project_id == project_id)
        .order_by(AgentTask.priority.desc(), AgentTask.created_at.desc())
    )
    return result.scalars().all()


@router.patch("/{project_id}/tasks/{task_id}/approve")
async def approve_task(project_id: int, task_id: int, db: AsyncSession = Depends(get_db)):
    task = await db.get(AgentTask, task_id)
    if not task or task.project_id != project_id:
        raise HTTPException(status_code=404)
    task.approved = True
    task.status = "queued"
    await db.commit()
    return task


@router.get("/{project_id}/rankings")
async def get_rankings(project_id: int, db: AsyncSession = Depends(get_db)):
    result = await db.execute(
        select(KeywordRanking)
        .where(KeywordRanking.project_id == project_id)
        .order_by(KeywordRanking.created_at.desc())
    )
    return result.scalars().all()


@router.get("/{project_id}/audits")
async def get_audits(project_id: int, db: AsyncSession = Depends(get_db)):
    result = await db.execute(
        select(SEOAudit)
        .where(SEOAudit.project_id == project_id)
        .order_by(SEOAudit.created_at.desc())
    )
    return result.scalars().all()


@router.get("/{project_id}/content")
async def get_content(project_id: int, db: AsyncSession = Depends(get_db)):
    result = await db.execute(
        select(GeneratedContent)
        .where(GeneratedContent.project_id == project_id)
        .order_by(GeneratedContent.created_at.desc())
    )
    return result.scalars().all()


@router.get("/{project_id}/activity")
async def get_activity(project_id: int, limit: int = 50, db: AsyncSession = Depends(get_db)):
    result = await db.execute(
        select(ActivityLog)
        .where(ActivityLog.project_id == project_id)
        .order_by(ActivityLog.created_at.desc())
        .limit(limit)
    )
    return result.scalars().all()
