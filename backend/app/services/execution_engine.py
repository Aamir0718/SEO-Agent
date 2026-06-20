"""
Website Execution Engine — applies SEO changes via CMS APIs or browser automation.
Supports WordPress, Shopify, and generic browser automation.
"""
from playwright.async_api import async_playwright
import httpx
import structlog

log = structlog.get_logger()


class ExecutionEngine:
    async def execute(self, action: dict, project_id: int) -> dict:
        action_type = action.get("task_type", "")
        platform = action.get("platform", "unknown")

        if platform == "wordpress":
            return await self._execute_wordpress(action)
        elif platform == "shopify":
            return await self._execute_shopify(action)
        else:
            return await self._execute_browser(action)

    async def _execute_wordpress(self, action: dict) -> dict:
        wp_url = action.get("wp_url")
        wp_user = action.get("wp_user")
        wp_pass = action.get("wp_app_password")

        if not all([wp_url, wp_user, wp_pass]):
            return {"success": False, "error": "WordPress credentials not configured"}

        task_type = action.get("task_type")

        async with httpx.AsyncClient(auth=(wp_user, wp_pass), timeout=30) as client:
            if task_type == "create_page":
                content = action.get("content", {})
                response = await client.post(
                    f"{wp_url}/wp-json/wp/v2/pages",
                    json={
                        "title": content.get("title"),
                        "content": content.get("html_content"),
                        "status": "draft",
                        "slug": content.get("slug"),
                        "excerpt": content.get("meta_description"),
                    },
                )
                if response.status_code in (200, 201):
                    data = response.json()
                    return {"success": True, "page_id": data.get("id"), "link": data.get("link")}

            elif task_type == "update_metadata":
                page_id = action.get("page_id")
                content = action.get("content", {})
                response = await client.post(
                    f"{wp_url}/wp-json/wp/v2/pages/{page_id}",
                    json={"title": content.get("optimized_title"), "excerpt": content.get("optimized_meta_description")},
                )
                return {"success": response.status_code in (200, 201)}

            elif task_type == "create_blog":
                content = action.get("content", {})
                response = await client.post(
                    f"{wp_url}/wp-json/wp/v2/posts",
                    json={
                        "title": content.get("title"),
                        "content": content.get("html_content"),
                        "status": "draft",
                        "slug": content.get("slug"),
                    },
                )
                if response.status_code in (200, 201):
                    data = response.json()
                    return {"success": True, "post_id": data.get("id"), "link": data.get("link")}

        return {"success": False, "error": "Task type not supported"}

    async def _execute_shopify(self, action: dict) -> dict:
        shop = action.get("shop_domain")
        token = action.get("shopify_token")

        if not all([shop, token]):
            return {"success": False, "error": "Shopify credentials not configured"}

        headers = {"X-Shopify-Access-Token": token, "Content-Type": "application/json"}
        task_type = action.get("task_type")

        async with httpx.AsyncClient(headers=headers, timeout=30) as client:
            if task_type == "create_page":
                content = action.get("content", {})
                response = await client.post(
                    f"https://{shop}/admin/api/2024-01/pages.json",
                    json={
                        "page": {
                            "title": content.get("title"),
                            "body_html": content.get("html_content"),
                            "handle": content.get("slug"),
                            "published": False,
                        }
                    },
                )
                if response.status_code in (200, 201):
                    data = response.json()
                    return {"success": True, "page_id": data["page"].get("id")}

        return {"success": False, "error": "Task type not supported for Shopify"}

    async def _execute_browser(self, action: dict) -> dict:
        """Generic browser automation for unsupported platforms."""
        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=True)
            page = await browser.new_page()
            try:
                url = action.get("target_url", "")
                if url:
                    await page.goto(url)
                    title = await page.title()
                    await browser.close()
                    return {
                        "success": True,
                        "note": "Browser automation completed",
                        "page_title": title,
                        "manual_action_required": True,
                        "action_description": action.get("description", ""),
                    }
            except Exception as e:
                await browser.close()
                return {"success": False, "error": str(e)}

        return {"success": False, "error": "Browser automation failed"}
