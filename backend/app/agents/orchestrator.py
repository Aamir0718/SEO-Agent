"""
AAMIR AI Orchestrator — Direct Groq pipeline (no LangGraph dependency).
Reliable sequential: crawl → analyze → reason → plan → stream events.
"""
from typing import AsyncGenerator
from groq import AsyncGroq
from app.core.config import settings
from app.api.websocket_manager import manager
import json
import asyncio
import structlog

log = structlog.get_logger()

SYSTEM_PROMPT = """You are AAMIR — an elite autonomous AI SEO operator. You think deeply, reason carefully, and execute SEO strategies with precision.

Your capabilities:
- Deep website crawling and technical SEO auditing
- Keyword ranking analysis and competitor intelligence
- Local SEO strategy for cities and specific areas
- Content generation: local pages, blogs, GBP posts
- Schema markup, metadata optimization, internal linking
- Autonomous execution on websites
- Continuous monitoring and re-optimization

You communicate like a confident, intelligent SEO expert. You are direct, insightful, and action-oriented.
Always explain WHY you're doing something, not just WHAT."""


class AamirOrchestrator:
    def __init__(self):
        self.client = AsyncGroq(api_key=settings.GROQ_API_KEY)
        self.model = settings.GROQ_MODEL
        self.fast_model = settings.GROQ_FAST_MODEL

    # ── Main analysis pipeline ─────────────────────────────────────────────

    async def _load_existing_context(self, project_id: int) -> dict:
        """Load already-done tasks and generated content so AI won't repeat them."""
        from app.core.database import AsyncSessionLocal
        from app.models.project import AgentTask, GeneratedContent
        from sqlalchemy import select

        async with AsyncSessionLocal() as db:
            # Tasks that are done or have content generated
            task_result = await db.execute(
                select(AgentTask).where(
                    AgentTask.project_id == project_id,
                    AgentTask.status.in_(["complete", "executing"]),
                )
            )
            done_tasks = task_result.scalars().all()

            # All approved (published) content
            content_result = await db.execute(
                select(GeneratedContent).where(
                    GeneratedContent.project_id == project_id,
                )
            )
            content_items = content_result.scalars().all()

        return {
            "done_task_titles": [t.title for t in done_tasks],
            "done_task_types": list({t.task_type for t in done_tasks}),
            "generated_content": [
                {"type": c.content_type, "title": c.title}
                for c in content_items
            ],
        }

    async def run_analysis(self, project_data: dict, project_id: int, on_event=None) -> dict:
        """Full analysis: crawl → SEO check → reason → action plan."""
        results = {}

        async def emit(event: dict):
            await manager.send(f"project:{project_id}", event)
            if on_event:
                await on_event(event)

        try:
            # Load existing context to avoid repeating done work
            existing_context = await self._load_existing_context(project_id)

            # Step 1 — Crawl
            await emit({"type": "tool_start", "tool": "crawl_website",
                        "input": {"url": project_data.get("website_url")}})
            from app.services.crawler import WebCrawler
            crawler = WebCrawler()
            crawl_data = await crawler.crawl(project_data.get("website_url", ""), max_pages=10)
            results["crawl"] = crawl_data
            await emit({"type": "tool_end", "tool": "crawl_website",
                        "output": f"Crawled {crawl_data.get('pages_crawled', 0)} pages"})

            # Step 2 — SEO analysis
            await emit({"type": "tool_start", "tool": "analyze_seo", "input": {}})
            from app.services.seo_analyzer import SEOAnalyzer
            analyzer = SEOAnalyzer()
            seo = analyzer.analyze(crawl_data, project_data.get("keywords", []))
            results["seo"] = seo
            await emit({"type": "tool_end", "tool": "analyze_seo",
                        "output": f"SEO score: {seo.get('score', 0):.0f}/100, {seo.get('issue_counts', {}).get('critical', 0)} critical issues"})

            # Step 3 — Rankings (live DuckDuckGo check, 60s hard timeout)
            await emit({"type": "tool_start", "tool": "get_keyword_rankings",
                        "input": {"keywords": project_data.get("keywords", [])}})
            from app.services.dataforseo import DataForSEOClient
            dfs = DataForSEOClient()
            domain = project_data.get("website_url", "").replace("https://", "").replace("http://", "").rstrip("/")
            try:
                ranking_data = await asyncio.wait_for(
                    dfs.get_rankings(domain, project_data.get("keywords", []), project_data.get("city", "")),
                    timeout=90,
                )
            except asyncio.TimeoutError:
                log.warning("ranking_step_timeout")
                ranking_data = {"rankings": {}, "source": "timeout"}
            results["rankings"] = ranking_data

            # Build summary for the emit
            ranking_summary = []
            for kw, d in ranking_data.get("rankings", {}).items():
                pos = d.get("position")
                ranking_summary.append(f"{kw}: #{pos}" if pos else f"{kw}: not found")
            await emit({"type": "tool_end", "tool": "get_keyword_rankings",
                        "output": " | ".join(ranking_summary) or "No ranking data"})

            # Step 4 — AI reasoning + action plan
            await emit({"type": "thinking", "content": "Reasoning about findings and building action plan..."})
            action_plan_raw = await self._generate_action_plan(
                project_data, crawl_data, seo, ranking_data, existing_context
            )
            results["action_plan"] = action_plan_raw

            await emit({"type": "thinking", "content": f"Created {len(action_plan_raw.get('action_plan', []))} prioritized tasks"})

            # Step 5 — Save to DB
            await self._save_results(project_id, project_data, seo, ranking_data, action_plan_raw)
            await emit({"type": "analysis_complete", "data": results})

        except Exception as e:
            log.error("analysis_error", error=str(e))
            await emit({"type": "error", "message": f"Analysis error: {str(e)}"})

        return results

    async def stream_analysis(self, project_data: dict, project_id: int) -> AsyncGenerator[dict, None]:
        """Yield events as the analysis progresses."""
        events = []
        lock = asyncio.Lock()

        async def collect(event):
            async with lock:
                events.append(event)

        task = asyncio.create_task(self.run_analysis(project_data, project_id, on_event=collect))

        while not task.done():
            await asyncio.sleep(0.2)
            async with lock:
                while events:
                    yield events.pop(0)

        async with lock:
            while events:
                yield events.pop(0)

        try:
            await task
        except Exception as e:
            yield {"type": "error", "message": str(e)}

    # ── Chat ───────────────────────────────────────────────────────────────

    async def chat(self, message: str, project_id: int, history: list[dict]) -> AsyncGenerator[str, None]:
        """Streaming conversational response."""
        messages = [{"role": "system", "content": SYSTEM_PROMPT + f"\n\nProject ID: {project_id}"}]
        for h in history[-10:]:
            messages.append({"role": h["role"], "content": h["content"]})
        messages.append({"role": "user", "content": message})

        stream = await self.client.chat.completions.create(
            model=self.model,
            messages=messages,
            max_tokens=2048,
            stream=True,
        )
        async for chunk in stream:
            delta = chunk.choices[0].delta.content
            if delta:
                yield delta

    # ── Voice ──────────────────────────────────────────────────────────────

    async def process_voice(self, transcript: str, project_id: int) -> str:
        """Process a voice command and return a response."""
        prompt = f"""Voice command received: "{transcript}"

Respond as AAMIR — the AI SEO operator. Be concise (2-3 sentences max).
If it's an action request (analyze, generate, optimize), confirm you'll start it.
If it's a question, answer it directly."""

        response = await self.client.chat.completions.create(
            model=self.fast_model,
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": prompt},
            ],
            max_tokens=300,
        )
        return response.choices[0].message.content or ""

    # ── Execute approved tasks ─────────────────────────────────────────────

    async def execute_plan(self, project_id: int, approved_tasks: list[dict]) -> AsyncGenerator[dict, None]:
        """Execute each approved task using appropriate service."""
        for task in approved_tasks:
            yield {"type": "task_start", "task": task}
            try:
                result = await self._execute_single_task(task, project_id)
                yield {"type": "task_complete", "task": task, "result": result}
            except Exception as e:
                yield {"type": "task_error", "task": task, "error": str(e)}

    # ── Private helpers ────────────────────────────────────────────────────

    async def _generate_action_plan(
        self, project_data: dict, crawl_data: dict, seo: dict, rankings: dict,
        existing_context: dict | None = None,
    ) -> dict:
        """Call Groq to reason about findings and produce structured action plan."""
        issues_summary = json.dumps(seo.get("issues", [])[:10], indent=2)
        opportunities = json.dumps(seo.get("opportunities", [])[:5], indent=2)

        # Format real ranking data meaningfully
        ranking_items = list(rankings.get("rankings", {}).items())[:10]
        ranking_lines = []
        for kw, data in ranking_items:
            pos = data.get("position")
            source = data.get("source", "")
            if pos:
                ranking_lines.append(f"  '{kw}': position #{pos} on Google")
            else:
                ranking_lines.append(f"  '{kw}': NOT found in top 100")
        ranking_summary = "\n".join(ranking_lines) if ranking_lines else "  No ranking data available"

        # Build context of already-done work
        ctx = existing_context or {}
        done_titles = ctx.get("done_task_titles", [])
        generated = ctx.get("generated_content", [])

        already_done_section = ""
        if done_titles or generated:
            done_list = "\n".join(f"  - {t}" for t in done_titles) if done_titles else "  (none)"
            generated_list = "\n".join(
                f"  - [{c['type']}] {c['title']}" for c in generated
            ) if generated else "  (none)"
            already_done_section = f"""
ALREADY COMPLETED TASKS (DO NOT suggest these again):
{done_list}

CONTENT ALREADY GENERATED (DO NOT create duplicates):
{generated_list}

Focus ONLY on NEW tasks not in the above lists. If local pages for some areas are done, suggest pages for remaining areas only."""

        prompt = f"""You are AAMIR, an expert AI SEO operator. Analyze these findings and create a prioritized action plan.

BUSINESS: {project_data.get('name')}
WEBSITE: {project_data.get('website_url')}
TYPE: {project_data.get('business_type')}
CITY: {project_data.get('city')}
AREAS: {', '.join(project_data.get('areas', []))}
KEYWORDS: {', '.join(project_data.get('keywords', []))}

SEO SCORE: {seo.get('score', 0):.0f}/100
PAGES CRAWLED: {crawl_data.get('pages_crawled', 0)}

REAL KEYWORD RANKINGS (live checked):
{ranking_summary}

TOP ISSUES:
{issues_summary}

OPPORTUNITIES:
{opportunities}
{already_done_section}

Create a JSON action plan. Return ONLY valid JSON, no other text:
{{
  "seo_score": {seo.get('score', 0):.0f},
  "key_findings": [
    "Finding 1 — be specific with actual ranking positions",
    "Finding 2 — be specific",
    "Finding 3 — be specific"
  ],
  "action_plan": [
    {{
      "id": "task_1",
      "priority": 9,
      "task_type": "local_page",
      "title": "Create local SEO page for [area] + [city]",
      "description": "Detailed description of what to do and why",
      "target_url": "/area-city",
      "impact": "high",
      "effort": "medium",
      "reasoning": "Why this task will improve rankings"
    }}
  ],
  "reasoning": "Your overall strategic summary in 2-3 sentences"
}}

Include 5-8 tasks. Only suggest tasks NOT already completed above. Cover: remaining local pages, metadata fixes, schema, blogs, GBP posts, internal links."""

        response = await self.client.chat.completions.create(
            model=self.model,
            messages=[{"role": "user", "content": prompt}],
            max_tokens=3000,
            temperature=0.2,
        )

        content = response.choices[0].message.content or ""
        try:
            start = content.find("{")
            end = content.rfind("}") + 1
            return json.loads(content[start:end])
        except Exception:
            # Fallback plan if JSON parsing fails
            return {
                "seo_score": seo.get("score", 0),
                "key_findings": ["SEO analysis completed", "Issues identified", "Action plan created"],
                "action_plan": self._default_tasks(project_data, seo),
                "reasoning": "Analysis complete. Tasks generated based on identified issues.",
            }

    def _default_tasks(self, project_data: dict, seo: dict) -> list:
        """Fallback task list based purely on SEO issues found."""
        tasks = []
        areas = project_data.get("areas", [])
        keywords = project_data.get("keywords", [])
        city = project_data.get("city", "")

        for i, area in enumerate(areas[:3]):
            tasks.append({
                "id": f"task_local_{i+1}",
                "priority": 9,
                "task_type": "local_page",
                "title": f"Create local SEO page for {area}, {city}",
                "description": f"Generate a fully optimized local landing page targeting customers in {area}.",
                "target_url": f"/{area.lower().replace(' ', '-')}-{city.lower().replace(' ', '-')}",
                "impact": "high",
                "effort": "medium",
                "reasoning": f"No dedicated page exists for {area} searches.",
            })

        if seo.get("issue_counts", {}).get("critical", 0) > 0:
            tasks.append({
                "id": "task_metadata",
                "priority": 8,
                "task_type": "metadata",
                "title": "Fix missing and duplicate title tags / meta descriptions",
                "description": "Rewrite all missing or duplicate title tags and meta descriptions with keyword-optimized versions.",
                "target_url": "/",
                "impact": "high",
                "effort": "low",
                "reasoning": "Missing metadata directly hurts CTR and rankings.",
            })

        tasks.append({
            "id": "task_schema",
            "priority": 7,
            "task_type": "schema",
            "title": "Add LocalBusiness schema markup",
            "description": "Implement JSON-LD LocalBusiness schema on all key pages.",
            "target_url": "/",
            "impact": "medium",
            "effort": "low",
            "reasoning": "Schema markup improves rich results and local pack visibility.",
        })

        tasks.append({
            "id": "task_gbp",
            "priority": 7,
            "task_type": "gbp_post",
            "title": "Generate 5 Google Business Profile posts",
            "description": "Create engaging GBP posts targeting local keywords to boost local pack rankings.",
            "target_url": "",
            "impact": "medium",
            "effort": "low",
            "reasoning": "Regular GBP activity signals relevance to Google.",
        })

        if keywords:
            tasks.append({
                "id": "task_blog",
                "priority": 6,
                "task_type": "blog",
                "title": f"Write SEO blog: Best {project_data.get('business_type', 'services')} in {city}",
                "description": "Create an informational blog post targeting high-volume local keywords.",
                "target_url": f"/blog/best-{project_data.get('business_type', 'services').lower().replace(' ', '-')}-{city.lower().replace(' ', '-')}",
                "impact": "medium",
                "effort": "medium",
                "reasoning": "Informational content builds topical authority and captures top-of-funnel traffic.",
            })

        return tasks

    async def _execute_single_task(self, task: dict, project_id: int) -> dict:
        """Route task to the right service."""
        from app.core.database import AsyncSessionLocal
        from app.models.project import Project, GeneratedContent

        task_type = task.get("task_type", "")

        async with AsyncSessionLocal() as db:
            project = await db.get(Project, project_id)
            if not project:
                return {"success": False, "error": "Project not found"}

            project_data = {
                "name": project.name,
                "business_type": project.business_type,
                "city": project.city,
                "keywords": project.keywords,
                "gbp_info": project.gbp_info,
            }

        from app.services.content_generator import ContentGenerator
        gen = ContentGenerator()
        content = None

        if task_type == "local_page":
            # Extract area name from task title (e.g. "Create local SEO page for RT Nagar, Bengaluru")
            title = task.get("title", "")
            area = project_data["city"]
            if "for " in title:
                area_part = title.split("for ")[-1].split(",")[0].strip()
                if area_part:
                    area = area_part
            content = await gen.generate_local_page(
                project_data["name"], project_data["business_type"],
                project_data["city"], area, project_data["keywords"],
                project_data.get("gbp_info", {}),
            )
        elif task_type in ("blog", "blog_post"):
            content = await gen.generate_blog(
                task.get("title", ""), project_data["keywords"],
                project_data["business_type"], project_data["city"],
            )
        elif task_type == "gbp_post":
            posts = await gen.generate_gbp_posts(
                project_data["name"], project_data["business_type"],
                project_data["city"], project_data["keywords"], count=5,
            )
            content = {
                "title": "GBP Posts Bundle",
                "html_content": json.dumps(posts, indent=2),
                "meta_description": f"5 GBP posts for {project_data['name']}",
            }
        elif task_type in ("metadata", "metadata_fix"):
            # Generate optimized meta tags for all pages
            meta_list = await gen.generate_meta_tags(
                [], project_data["name"], project_data["keywords"]
            )
            content = {
                "title": task.get("title", "Metadata Optimization"),
                "html_content": json.dumps(meta_list, indent=2),
                "meta_description": "Optimized meta titles and descriptions for all pages.",
            }
        elif task_type in ("schema", "internal_link"):
            # Non-AI tasks: mark complete with instructions
            content = {
                "title": task.get("title", task_type),
                "html_content": f"<h2>{task.get('title')}</h2><p>{task.get('description')}</p><p><strong>Reasoning:</strong> {task.get('reasoning', '')}</p>",
                "meta_description": task.get("description", ""),
            }

        if content:
            # Ensure html_content is always a plain string, never a JSON blob
            html = content.get("html_content", "")
            if isinstance(html, (dict, list)):
                html = json.dumps(html, indent=2)

            async with AsyncSessionLocal() as db:
                row = GeneratedContent(
                    project_id=project_id,
                    content_type=task_type,
                    title=content.get("title", task.get("title", "")),
                    content=html,
                    meta_description=content.get("meta_description", ""),
                    target_keyword=(project_data["keywords"][0] if project_data["keywords"] else ""),
                    target_url=content.get("slug", task.get("target_url", "")),
                )
                db.add(row)
                await db.commit()
            return {"success": True, "content_generated": True, "title": content.get("title")}

        return {"success": True, "note": f"Task type '{task_type}' logged — manual action needed"}

    async def _save_results(self, project_id: int, project_data: dict, seo: dict, rankings: dict, plan: dict):
        """Persist audit results and tasks to the database. Deduplicates tasks by title."""
        from app.core.database import AsyncSessionLocal
        from app.models.project import SEOAudit, AgentTask, KeywordRanking
        from sqlalchemy import select

        async with AsyncSessionLocal() as db:
            # Save audit
            audit = SEOAudit(
                project_id=project_id,
                score=seo.get("score", 0),
                issues=seo.get("issues", []),
                opportunities=seo.get("opportunities", []),
                strategy=plan,
                raw_data={"rankings": rankings},
                status="complete",
            )
            db.add(audit)

            # Load existing task titles to avoid duplicates
            existing_result = await db.execute(
                select(AgentTask.title).where(AgentTask.project_id == project_id)
            )
            existing_titles = {row[0].lower().strip() for row in existing_result.all()}

            # Save only NEW tasks
            added = 0
            for task in plan.get("action_plan", []):
                title = task.get("title", "").strip()
                if title.lower() in existing_titles:
                    log.info("skipping_duplicate_task", title=title)
                    continue
                t = AgentTask(
                    project_id=project_id,
                    task_type=task.get("task_type", "general"),
                    title=title,
                    description=task.get("description", ""),
                    status="pending",
                    priority=task.get("priority", 5),
                    approved=False,
                    reasoning=task.get("reasoning", ""),
                    result={},
                )
                db.add(t)
                existing_titles.add(title.lower())
                added += 1

            log.info("tasks_saved", new=added, skipped_duplicates=len(plan.get("action_plan", [])) - added)

            # Delete old rankings and reinsert fresh (avoids duplicate-row errors)
            from sqlalchemy import delete as sql_delete
            await db.execute(
                sql_delete(KeywordRanking).where(KeywordRanking.project_id == project_id)
            )
            for kw, data in rankings.get("rankings", {}).items():
                r = KeywordRanking(
                    project_id=project_id,
                    keyword=kw,
                    position=data.get("position"),
                    url=data.get("url"),
                )
                db.add(r)

            await db.commit()
