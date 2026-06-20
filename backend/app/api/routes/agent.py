"""
Agent routes — trigger AI analysis, chat, execution, voice commands.
"""
from fastapi import APIRouter, Depends, HTTPException, BackgroundTasks
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from pydantic import BaseModel
from app.core.database import get_db
from app.models.project import Project, AgentTask, SEOAudit, ActivityLog
from app.agents.orchestrator import AamirOrchestrator
from app.api.websocket_manager import manager
import json
import asyncio
import structlog

log = structlog.get_logger()
router = APIRouter(prefix="/agent", tags=["agent"])
orchestrator = AamirOrchestrator()


class ChatMessage(BaseModel):
    message: str
    project_id: int
    history: list[dict] = []


class VoiceCommand(BaseModel):
    transcript: str
    project_id: int | None = None


@router.post("/analyze/{project_id}")
async def start_analysis(
    project_id: int,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
):
    project = await db.get(Project, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    project.status = "analyzing"
    entry = ActivityLog(
        project_id=project_id,
        event_type="analysis_started",
        title="SEO Analysis Started",
        detail=f"AAMIR is analyzing {project.website_url}",
        level="info",
    )
    db.add(entry)
    await db.commit()

    # Collect project data before passing to background task
    project_data = {
        "name": project.name,
        "website_url": project.website_url,
        "business_type": project.business_type,
        "city": project.city,
        "areas": project.areas,
        "keywords": project.keywords,
        "gbp_info": project.gbp_info,
    }

    background_tasks.add_task(_run_analysis, project_id, project_data)
    return {"status": "started", "project_id": project_id}


async def _run_analysis(project_id: int, project_data: dict):
    from app.core.database import AsyncSessionLocal
    try:
        await orchestrator.run_analysis(project_data, project_id)

        async with AsyncSessionLocal() as db:
            entry = ActivityLog(
                project_id=project_id,
                event_type="analysis_complete",
                title="SEO Analysis Complete",
                detail="AAMIR finished analyzing and created your action plan.",
                level="success",
            )
            db.add(entry)
            project = await db.get(Project, project_id)
            if project:
                project.status = "active"
            await db.commit()

    except Exception as e:
        log.error("analysis_failed", project_id=project_id, error=str(e))
        await manager.send(f"project:{project_id}", {"type": "error", "message": str(e)})
        async with AsyncSessionLocal() as db:
            project = await db.get(Project, project_id)
            if project:
                project.status = "failed"
            err_entry = ActivityLog(
                project_id=project_id,
                event_type="analysis_error",
                title="SEO Analysis Failed",
                detail=str(e),
                level="error",
            )
            db.add(err_entry)
            await db.commit()


@router.post("/chat")
async def chat(data: ChatMessage, db: AsyncSession = Depends(get_db)):
    full_response = ""
    async for chunk in orchestrator.chat(data.message, data.project_id, data.history):
        full_response += chunk
    return {"response": full_response, "project_id": data.project_id}


@router.get("/chat/{project_id}")
async def chat_stream(project_id: int, message: str):
    async def generate():
        async for chunk in orchestrator.chat(message, project_id, []):
            yield f"data: {json.dumps({'content': chunk})}\n\n"
        yield "data: [DONE]\n\n"
    return StreamingResponse(generate(), media_type="text/event-stream")


@router.post("/voice-command")
async def process_voice_command(data: VoiceCommand):
    action = "chat"
    t = data.transcript.lower()
    if any(w in t for w in ["analyze", "audit", "check"]):
        action = "analyze"
    elif any(w in t for w in ["generate", "create", "write"]):
        action = "generate"
    elif any(w in t for w in ["optimize", "improve", "fix"]):
        action = "optimize"

    response = await orchestrator.process_voice(data.transcript, data.project_id or 0)
    return {"action": action, "response": response, "project_id": data.project_id}


@router.post("/execute/{project_id}")
async def execute_approved_tasks(
    project_id: int,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(AgentTask).where(
            AgentTask.project_id == project_id,
            AgentTask.approved == True,
            AgentTask.status == "queued",
        )
    )
    tasks = result.scalars().all()
    if not tasks:
        return {"message": "No approved tasks to execute", "count": 0}

    task_dicts = [
        {"id": t.id, "title": t.title, "description": t.description, "task_type": t.task_type}
        for t in tasks
    ]
    background_tasks.add_task(_execute_tasks, project_id, task_dicts)
    return {"status": "executing", "task_count": len(tasks)}


async def _execute_tasks(project_id: int, tasks: list[dict]):
    from app.core.database import AsyncSessionLocal
    async for event in orchestrator.execute_plan(project_id, tasks):
        await manager.send(f"project:{project_id}", event)
        if event.get("type") == "task_complete":
            async with AsyncSessionLocal() as db:
                task_id = event["task"].get("id")
                if task_id:
                    task = await db.get(AgentTask, task_id)
                    if task:
                        task.status = "completed"
                        task.result = event.get("result", {})
                        await db.commit()
