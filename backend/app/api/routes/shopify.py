"""
Shopify integration routes — connect store, analyze theme, publish content.
"""
import os

from fastapi import APIRouter, Depends, HTTPException, BackgroundTasks, Query
from fastapi.responses import RedirectResponse, HTMLResponse
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from pydantic import BaseModel
from urllib.parse import urlencode
import secrets
import hmac
import hashlib
import httpx
from app.core.database import get_db
from app.models.project import Project, GeneratedContent, ActivityLog
from app.services.shopify_service import ShopifyService
import structlog

log = structlog.get_logger()
router = APIRouter(prefix="/shopify", tags=["shopify"])

# ── OAuth config ───────────────────────────────────────────────────────────
SHOPIFY_CLIENT_ID     = os.getenv("SHOPIFY_CLIENT_ID")
SHOPIFY_CLIENT_SECRET = os.getenv("SHOPIFY_CLIENT_SECRET")
SHOPIFY_SCOPES        = (
    "read_themes,write_themes,"
    "read_content,write_content,"
    "read_online_store_pages,write_online_store_pages"
)
SHOPIFY_REDIRECT_URI  = "http://localhost:8000/api/shopify/oauth/callback"
UI_BASE               = "http://localhost:3000"

# In-memory state → project_id map (single-process dev server is fine)
_oauth_states: dict[str, int] = {}


class ShopifyCredentials(BaseModel):
    project_id: int
    store_url: str      # e.g. thegreenbridge.myshopify.com
    access_token: str   # shpat_...


class PublishRequest(BaseModel):
    project_id: int
    content_ids: list[int] = []   # empty = publish all unpublished


# ── OAuth 2.0 flow ─────────────────────────────────────────────────────────

@router.get("/oauth/start/{project_id}")
async def oauth_start(
    project_id: int,
    shop: str = Query(..., description="e.g. greenbridge-3.myshopify.com"),
    db: AsyncSession = Depends(get_db),
):
    """Generate and return the Shopify authorization URL for this project."""
    project = await db.get(Project, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    # Normalise shop hostname
    shop = shop.replace("https://", "").replace("http://", "").rstrip("/")
    if not shop.endswith(".myshopify.com"):
        shop = shop.split(".")[0] + ".myshopify.com"

    state = secrets.token_urlsafe(24)
    _oauth_states[state] = {"project_id": project_id, "shop": shop}

    params = {
        "client_id": SHOPIFY_CLIENT_ID,
        "scope": SHOPIFY_SCOPES,
        "redirect_uri": SHOPIFY_REDIRECT_URI,
        "state": state,
    }
    auth_url = f"https://{shop}/admin/oauth/authorize?{urlencode(params)}"
    return {"auth_url": auth_url, "state": state}


@router.get("/oauth/callback")
async def oauth_callback(
    code: str = Query(None),
    shop: str = Query(None),
    state: str = Query(None),
    error: str = Query(None),
    db: AsyncSession = Depends(get_db),
):
    """Shopify redirects here after the merchant approves the app."""
    if error:
        return HTMLResponse(
            f"<script>window.opener?.postMessage({{shopify:'error',msg:'{error}'}},'{UI_BASE}');"
            f"window.close();</script>",
            status_code=200,
        )

    if not state or state not in _oauth_states:
        raise HTTPException(status_code=400, detail="Invalid or expired state — please try again.")

    saved = _oauth_states.pop(state)
    project_id: int = saved["project_id"]
    saved_shop: str = saved["shop"]

    # Exchange code for permanent offline access token
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            r = await client.post(
                f"https://{saved_shop}/admin/oauth/access_token",
                json={
                    "client_id": SHOPIFY_CLIENT_ID,
                    "client_secret": SHOPIFY_CLIENT_SECRET,
                    "code": code,
                },
                headers={"Content-Type": "application/json"},
            )
            if r.status_code != 200:
                log.error("shopify_token_exchange_failed", status=r.status_code, body=r.text)
                raise HTTPException(status_code=400, detail=f"Token exchange failed: {r.text}")
            token_data = r.json()
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Token exchange error: {str(e)}")

    access_token = token_data.get("access_token")
    if not access_token:
        raise HTTPException(status_code=400, detail="Shopify did not return an access token.")

    # Verify & analyze theme
    svc = ShopifyService(saved_shop, access_token)
    try:
        shop_info = await svc.verify()
    except Exception as e:
        shop_info = {}
        log.warning("shopify_verify_after_oauth_failed", error=str(e))

    try:
        theme_info = await svc.analyze_theme()
    except Exception as e:
        theme_info = {"error": str(e)}

    # Persist credentials in project.meta
    project = await db.get(Project, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    meta = project.meta or {}
    meta["shopify"] = {
        "store": saved_shop,
        "token": access_token,
        "shop_name": shop_info.get("name", ""),
        "theme_info": theme_info,
        "connected": True,
    }
    project.meta = meta
    await db.commit()

    log.info("shopify_oauth_complete", project_id=project_id, shop=saved_shop)

    # Close the popup — the main window's status poll will pick up the new state
    return HTMLResponse(
        f"<html><head><title>Connected!</title></head><body style='font-family:sans-serif;"
        f"background:#0f1117;color:#34d399;display:flex;align-items:center;justify-content:center;"
        f"height:100vh;margin:0;'>"
        f"<div style='text-align:center'>"
        f"<div style='font-size:2.5rem;margin-bottom:16px'>✅</div>"
        f"<h2 style='margin:0 0 8px'>Shopify Connected!</h2>"
        f"<p style='color:#94a3b8;margin:0 0 20px'>Shop: {shop_info.get('name', saved_shop)}</p>"
        f"<p style='color:#64748b;font-size:0.85rem'>You can close this window.</p>"
        f"</div>"
        f"<script>"
        f"  window.opener && window.opener.postMessage({{shopify:'connected',shop:'{saved_shop}'}},'{UI_BASE}');"
        f"  setTimeout(()=>window.close(), 2000);"
        f"</script>"
        f"</body></html>",
        status_code=200,
    )


# ── Connect & verify (direct token — kept for backward compat) ─────────────

@router.post("/connect")
async def connect_shopify(data: ShopifyCredentials, db: AsyncSession = Depends(get_db)):
    """Verify credentials, save to project, analyze theme."""
    project = await db.get(Project, data.project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    svc = ShopifyService(data.store_url, data.access_token)

    try:
        shop = await svc.verify()
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Shopify connection failed: {str(e)}")

    # Analyze theme
    try:
        theme_info = await svc.analyze_theme()
    except Exception as e:
        theme_info = {"error": str(e)}

    # Save credentials + theme info in project meta
    meta = project.meta or {}
    meta["shopify"] = {
        "store": data.store_url,
        "token": data.access_token,
        "shop_name": shop.get("name", ""),
        "theme_info": theme_info,
        "connected": True,
    }
    project.meta = meta
    await db.commit()

    return {
        "connected": True,
        "shop_name": shop.get("name"),
        "shop_domain": shop.get("domain"),
        "theme_info": {
            "primary_color": theme_info.get("primary_color"),
            "has_blog_template": theme_info.get("has_blog_template"),
            "has_article_template": theme_info.get("has_article_template"),
            "has_page_template": theme_info.get("has_page_template"),
        },
    }


# ── Setup templates ────────────────────────────────────────────────────────

@router.post("/setup-templates/{project_id}")
async def setup_templates(project_id: int, db: AsyncSession = Depends(get_db)):
    """Create blog/article/page templates in the theme if missing."""
    project = await db.get(Project, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    shopify_meta = (project.meta or {}).get("shopify")
    if not shopify_meta or not shopify_meta.get("connected"):
        raise HTTPException(status_code=400, detail="Shopify not connected. Use /connect first.")

    svc = ShopifyService(shopify_meta["store"], shopify_meta["token"])
    theme_info = shopify_meta.get("theme_info", {})

    try:
        result = await svc.ensure_templates(theme_info)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Template setup failed: {str(e)}")

    return {"success": True, "templates_created": result.get("templates_created", [])}


# ── Publish content ────────────────────────────────────────────────────────

@router.post("/publish")
async def publish_content(
    data: PublishRequest,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
):
    """Publish generated content directly to Shopify."""
    project = await db.get(Project, data.project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    shopify_meta = (project.meta or {}).get("shopify")
    if not shopify_meta or not shopify_meta.get("connected"):
        raise HTTPException(status_code=400, detail="Shopify not connected")

    # Get content to publish
    if data.content_ids:
        result = await db.execute(
            select(GeneratedContent).where(
                GeneratedContent.project_id == data.project_id,
                GeneratedContent.id.in_(data.content_ids),
            )
        )
    else:
        result = await db.execute(
            select(GeneratedContent).where(
                GeneratedContent.project_id == data.project_id,
                GeneratedContent.approved == False,
                GeneratedContent.content_type.in_(["local_page", "blog", "blog_post"]),
            )
        )
    items = result.scalars().all()

    if not items:
        return {"message": "No content to publish", "count": 0}

    item_dicts = [
        {
            "id": item.id,
            "content_type": item.content_type,
            "title": item.title,
            "content": item.content,
            "meta_description": item.meta_description,
            "target_url": item.target_url,
        }
        for item in items
    ]

    background_tasks.add_task(
        _publish_all,
        data.project_id,
        shopify_meta["store"],
        shopify_meta["token"],
        item_dicts,
    )

    return {"status": "publishing", "count": len(items)}


async def _publish_all(project_id: int, store: str, token: str, items: list[dict]):
    from app.core.database import AsyncSessionLocal
    svc = ShopifyService(store, token)
    results = []

    for item in items:
        try:
            result = await svc.publish_content_item(item, store)
            results.append({"id": item["id"], "success": True, **result})

            # Mark as approved (published) in DB
            async with AsyncSessionLocal() as db:
                content = await db.get(GeneratedContent, item["id"])
                if content:
                    content.approved = True
                    meta = {}
                    if isinstance(content.schema_markup, dict):
                        meta = content.schema_markup
                    meta["shopify_url"] = result.get("url", "")
                    content.schema_markup = meta
                    await db.commit()

        except Exception as e:
            log.error("shopify_publish_error", item_id=item["id"], error=str(e))
            results.append({"id": item["id"], "success": False, "error": str(e)})

    # Log activity
    succeeded = sum(1 for r in results if r.get("success"))
    async with AsyncSessionLocal() as db:
        entry = ActivityLog(
            project_id=project_id,
            event_type="shopify_published",
            title=f"Published {succeeded}/{len(results)} items to Shopify",
            detail="\n".join([
                f"✓ {r.get('url', r.get('id'))}" if r.get("success")
                else f"✗ {r.get('error')}"
                for r in results
            ]),
            level="success" if succeeded == len(results) else "warning",
        )
        db.add(entry)
        await db.commit()


# ── Reset published flag ───────────────────────────────────────────────────

@router.post("/reset-published/{project_id}")
async def reset_published(project_id: int, db: AsyncSession = Depends(get_db)):
    """Mark all content as unpublished so Publish All can push them again."""
    result = await db.execute(
        select(GeneratedContent).where(GeneratedContent.project_id == project_id)
    )
    items = result.scalars().all()
    for item in items:
        item.approved = False
    await db.commit()
    return {"reset": len(items), "message": f"Reset {len(items)} items — ready to republish"}


# ── Clean nav (remove injected links) ─────────────────────────────────────

@router.post("/clean-nav/{project_id}")
async def clean_nav(project_id: int, db: AsyncSession = Depends(get_db)):
    """Remove any AAMIR-injected page/blog links from the theme nav."""
    project = await db.get(Project, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    shopify_meta = (project.meta or {}).get("shopify")
    if not shopify_meta or not shopify_meta.get("connected"):
        raise HTTPException(status_code=400, detail="Shopify not connected")

    svc = ShopifyService(shopify_meta["store"], shopify_meta["token"])

    # Check the same candidate files
    candidates = [
        "sections/header.liquid",
        "sections/header-group.liquid",
        "snippets/nav.liquid",
        "snippets/navigation.liquid",
        "layout/theme.liquid",
    ]

    cleaned = []
    import re as _re

    for key in candidates:
        content = await svc.read_asset(key)
        if not content:
            continue

        original = content

        # Remove any <li><a href="/pages/...">...</a></li> lines we injected
        content = _re.sub(
            r'\s*<li><a href="/pages/[^"]*">[^<]*</a></li>', "", content
        )
        # Remove any <li><a href="/blogs/locations/...">...</a></li>
        content = _re.sub(
            r'\s*<li><a href="/blogs/[^"]*">[^<]*</a></li>', "", content
        )
        # Also plain <a href="/pages/..."> lines (non-li style)
        content = _re.sub(
            r'\s*<a href="/pages/[^"]*">[^<]*</a>', "", content
        )
        content = _re.sub(
            r'\s*<a href="/blogs/locations/[^"]*">[^<]*</a>', "", content
        )

        if content != original:
            await svc.write_asset(key, content)
            cleaned.append(key)

    if not cleaned:
        return {"message": "Nothing to remove — nav already clean", "files": []}

    return {"message": f"Removed injected links from: {', '.join(cleaned)}", "files": cleaned}


# ── Inject nav links ───────────────────────────────────────────────────────

@router.post("/inject-nav/{project_id}")
async def inject_nav(project_id: int, db: AsyncSession = Depends(get_db)):
    """Read published pages from Shopify and inject their links into the theme nav."""
    project = await db.get(Project, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    shopify_meta = (project.meta or {}).get("shopify")
    if not shopify_meta or not shopify_meta.get("connected"):
        raise HTTPException(status_code=400, detail="Shopify not connected")

    svc = ShopifyService(shopify_meta["store"], shopify_meta["token"])

    try:
        pages = await svc.get_published_pages()
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Could not fetch pages: {str(e)}")

    if not pages:
        return {"message": "No published pages found to add to nav", "injected": 0}

    links = [{"title": p["title"], "url": p["url"]} for p in pages]

    try:
        result = await svc.inject_nav_links(links)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Nav injection failed: {str(e)}")

    return result


# ── Status ─────────────────────────────────────────────────────────────────

@router.get("/status/{project_id}")
async def shopify_status(project_id: int, db: AsyncSession = Depends(get_db)):
    """Return Shopify connection status for a project."""
    project = await db.get(Project, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    shopify_meta = (project.meta or {}).get("shopify", {})
    return {
        "connected": shopify_meta.get("connected", False),
        "shop_name": shopify_meta.get("shop_name", ""),
        "store": shopify_meta.get("store", ""),
        "theme_info": shopify_meta.get("theme_info", {}),
    }
