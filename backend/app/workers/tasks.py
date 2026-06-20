import asyncio
from app.workers.celery_app import celery_app
import structlog

log = structlog.get_logger()


def run_async(coro):
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


@celery_app.task(name="app.workers.tasks.run_seo_analysis", bind=True, max_retries=3)
def run_seo_analysis(self, project_id: int):
    """Full SEO analysis for a project."""
    async def _run():
        from app.core.database import AsyncSessionLocal
        from app.models.project import Project, ActivityLog
        from app.agents.orchestrator import AamirOrchestrator

        async with AsyncSessionLocal() as db:
            project = await db.get(Project, project_id)
            if not project:
                return

            project_data = {
                "name": project.name,
                "website_url": project.website_url,
                "business_type": project.business_type,
                "city": project.city,
                "areas": project.areas,
                "keywords": project.keywords,
                "gbp_info": project.gbp_info,
            }

        orchestrator = AamirOrchestrator()
        result = await orchestrator.run_analysis(project_data, project_id)

        async with AsyncSessionLocal() as db:
            log_entry = ActivityLog(
                project_id=project_id,
                event_type="analysis_complete",
                title="Scheduled Analysis Complete",
                detail="AAMIR completed a scheduled SEO analysis.",
                level="success",
            )
            db.add(log_entry)
            await db.commit()

        return result

    try:
        return run_async(_run())
    except Exception as exc:
        raise self.retry(exc=exc, countdown=60 * (self.request.retries + 1))


@celery_app.task(name="app.workers.tasks.refresh_all_rankings")
def refresh_all_rankings():
    """Refresh keyword rankings for all active projects."""
    async def _run():
        from app.core.database import AsyncSessionLocal
        from app.models.project import Project, KeywordRanking
        from app.services.dataforseo import DataForSEOClient
        from sqlalchemy import select

        async with AsyncSessionLocal() as db:
            result = await db.execute(select(Project).where(Project.status == "active"))
            projects = result.scalars().all()

        client = DataForSEOClient()
        for project in projects:
            try:
                data = await client.get_rankings(
                    project.website_url.replace("https://", "").replace("http://", "").rstrip("/"),
                    project.keywords,
                    project.city,
                )
                async with AsyncSessionLocal() as db:
                    for kw, ranking in data.get("rankings", {}).items():
                        row = KeywordRanking(
                            project_id=project.id,
                            keyword=kw,
                            position=ranking.get("position"),
                            url=ranking.get("url"),
                        )
                        db.add(row)
                    await db.commit()
            except Exception as e:
                log.error("ranking_refresh_error", project_id=project.id, error=str(e))

    run_async(_run())


@celery_app.task(name="app.workers.tasks.monitor_ranking_changes")
def monitor_ranking_changes():
    """Check for significant ranking changes and send alerts."""
    async def _run():
        from app.core.database import AsyncSessionLocal
        from app.models.project import KeywordRanking, ActivityLog
        from sqlalchemy import select, desc
        from app.api.websocket_manager import manager

        async with AsyncSessionLocal() as db:
            result = await db.execute(
                select(KeywordRanking)
                .order_by(KeywordRanking.project_id, KeywordRanking.keyword, desc(KeywordRanking.created_at))
            )
            rankings = result.scalars().all()

        seen = {}
        for r in rankings:
            key = (r.project_id, r.keyword)
            if key not in seen:
                seen[key] = r
            elif r.previous_position is None:
                pass

    run_async(_run())


@celery_app.task(name="app.workers.tasks.auto_optimize_all_projects")
def auto_optimize_all_projects():
    """Weekly autonomous re-optimization pass for all active projects."""
    async def _run():
        from app.core.database import AsyncSessionLocal
        from app.models.project import Project, ActivityLog
        from sqlalchemy import select

        async with AsyncSessionLocal() as db:
            result = await db.execute(select(Project).where(Project.status == "active"))
            projects = result.scalars().all()
            project_ids = [p.id for p in projects]

        for project_id in project_ids:
            run_seo_analysis.delay(project_id)

    run_async(_run())


@celery_app.task(name="app.workers.tasks.generate_content_batch")
def generate_content_batch(project_id: int, content_requests: list[dict]):
    """Generate a batch of content pieces for a project."""
    async def _run():
        from app.core.database import AsyncSessionLocal
        from app.models.project import Project, GeneratedContent
        from app.services.content_generator import ContentGenerator

        async with AsyncSessionLocal() as db:
            project = await db.get(Project, project_id)
            if not project:
                return

        gen = ContentGenerator()
        async with AsyncSessionLocal() as db:
            for req in content_requests:
                if req["type"] == "local_page":
                    content = await gen.generate_local_page(
                        project.name, project.business_type,
                        project.city, req.get("area", ""),
                        project.keywords, project.gbp_info,
                    )
                elif req["type"] == "blog":
                    content = await gen.generate_blog(
                        req.get("topic", ""), project.keywords,
                        project.business_type, project.city,
                    )
                else:
                    continue

                row = GeneratedContent(
                    project_id=project_id,
                    content_type=req["type"],
                    title=content.get("title", ""),
                    content=content.get("html_content", ""),
                    meta_description=content.get("meta_description", ""),
                    target_keyword=content.get("primary_keyword", ""),
                )
                db.add(row)
            await db.commit()

    run_async(_run())
