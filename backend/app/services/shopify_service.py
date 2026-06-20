"""
Shopify Admin API integration for AAMIR.
Reads the live theme, generates matching templates, publishes content directly.
"""
import httpx
import json
import re
import asyncio
from typing import Optional
import structlog

log = structlog.get_logger()

API_VERSION = "2024-10"


class ShopifyService:
    def __init__(self, store: str, token: str):
        # Normalise store URL → just the .myshopify.com hostname
        store = store.replace("https://", "").replace("http://", "").rstrip("/")
        if not store.endswith(".myshopify.com"):
            store = store.split(".")[0] + ".myshopify.com"
        self.store = store
        self.token = token
        self.base = f"https://{store}/admin/api/{API_VERSION}"
        self.headers = {
            "X-Shopify-Access-Token": token,
            "Content-Type": "application/json",
        }
        self._theme_id: Optional[int] = None

    # ── Connection ─────────────────────────────────────────────────────────

    async def verify(self) -> dict:
        """Check credentials work. Returns shop info or raises."""
        async with httpx.AsyncClient(timeout=15) as client:
            r = await client.get(f"{self.base}/shop.json", headers=self.headers)
            r.raise_for_status()
            return r.json().get("shop", {})

    # ── Theme ──────────────────────────────────────────────────────────────

    async def get_active_theme_id(self) -> int:
        if self._theme_id:
            return self._theme_id
        async with httpx.AsyncClient(timeout=15) as client:
            r = await client.get(f"{self.base}/themes.json", headers=self.headers)
            r.raise_for_status()
            themes = r.json().get("themes", [])
            for t in themes:
                if t.get("role") == "main":
                    self._theme_id = t["id"]
                    return t["id"]
        raise ValueError("No active theme found")

    async def read_asset(self, key: str) -> str:
        """Read a theme file by its key (e.g. 'layout/theme.liquid')."""
        theme_id = await self.get_active_theme_id()
        async with httpx.AsyncClient(timeout=20) as client:
            r = await client.get(
                f"{self.base}/themes/{theme_id}/assets.json",
                headers=self.headers,
                params={"asset[key]": key},
            )
            if r.status_code == 404:
                return ""
            r.raise_for_status()
            return r.json().get("asset", {}).get("value", "")

    async def write_asset(self, key: str, value: str) -> bool:
        """Write / create a theme file."""
        theme_id = await self.get_active_theme_id()
        async with httpx.AsyncClient(timeout=30) as client:
            r = await client.put(
                f"{self.base}/themes/{theme_id}/assets.json",
                headers=self.headers,
                json={"asset": {"key": key, "value": value}},
            )
            r.raise_for_status()
            return True

    async def asset_exists(self, key: str) -> bool:
        return bool(await self.read_asset(key))

    # ── Theme analysis ─────────────────────────────────────────────────────

    async def analyze_theme(self) -> dict:
        """
        Read key theme files and extract colors, fonts, and nav structure.
        Returns a dict with everything AAMIR needs to generate matching templates.
        """
        # Read files in parallel
        files = await asyncio.gather(
            self.read_asset("layout/theme.liquid"),
            self.read_asset("assets/base.css"),
            self.read_asset("assets/theme.css"),
            self.read_asset("assets/application.css"),
            self.read_asset("sections/header.liquid"),
            self.read_asset("snippets/header.liquid"),
            self.read_asset("templates/page.liquid"),
        )
        theme_liquid, base_css, theme_css, app_css, header_sec, header_snip, page_tpl = files

        css_content = base_css or theme_css or app_css or ""
        header_content = header_sec or header_snip or ""

        # Extract CSS custom properties
        css_vars = {}
        for match in re.finditer(r"--([\w-]+)\s*:\s*([^;}\n]+)", css_content):
            css_vars[match.group(1)] = match.group(2).strip()

        # Find primary/accent colors
        green_colors = [v for k, v in css_vars.items()
                        if any(w in k.lower() for w in ["primary", "accent", "green", "brand"])]

        # Extract font families
        fonts = re.findall(r"font-family:\s*([^;}\n]+)", css_content)
        primary_font = fonts[0].strip() if fonts else "inherit"

        # Detect background color
        bg_match = re.search(r"(?:background|--color-background)[^:]*:\s*(#[0-9a-fA-F]{3,8}|rgb[^;]+)", css_content)
        bg_color = bg_match.group(1) if bg_match else "#f5f0e8"

        # Check existing templates
        has_page = bool(page_tpl)
        has_blog = await self.asset_exists("templates/blog.liquid")
        has_article = await self.asset_exists("templates/article.liquid")

        return {
            "css_vars": css_vars,
            "primary_color": green_colors[0] if green_colors else "#01A551",
            "font_family": primary_font,
            "bg_color": bg_color,
            "has_page_template": has_page,
            "has_blog_template": has_blog,
            "has_article_template": has_article,
            "header_snippet": header_content[:2000],  # for context
            "page_template": page_tpl[:2000] if page_tpl else "",
            "theme_liquid_head": theme_liquid[:3000] if theme_liquid else "",
        }

    # ── Template generation ────────────────────────────────────────────────

    def _blog_listing_template(self, primary: str, bg: str, font: str) -> str:
        return f"""<div style="background:{bg}; min-height:60vh; padding:60px 20px;">
  <div style="max-width:1100px; margin:0 auto;">
    <div style="text-align:center; margin-bottom:48px;">
      <h1 style="font-family:{font}; font-size:2.4rem; color:{primary}; font-weight:400; margin-bottom:12px;">
        {{{{ blog.title }}}}
      </h1>
      <p style="color:#666; font-size:1rem;">Tips, guides and plant care advice from GreenBridge</p>
    </div>
    {{% if blog.articles.size > 0 %}}
      <div style="display:grid; grid-template-columns:repeat(auto-fill,minmax(320px,1fr)); gap:28px;">
        {{% for article in blog.articles %}}
          <a href="{{{{ article.url }}}}" style="text-decoration:none; color:inherit;">
            <div style="background:#fff; border-radius:12px; overflow:hidden; box-shadow:0 2px 16px rgba(0,0,0,0.07); height:100%;">
              {{% if article.image %}}
                <img src="{{{{ article.image | img_url: '600x400', crop: 'center' }}}}"
                     alt="{{{{ article.image.alt | escape }}}}"
                     style="width:100%; height:210px; object-fit:cover; display:block;">
              {{% else %}}
                <div style="width:100%; height:210px; background:#e8f5ee; display:flex; align-items:center; justify-content:center; font-size:2.8rem;">🌿</div>
              {{% endif %}}
              <div style="padding:24px;">
                <p style="color:#888; font-size:0.78rem; margin-bottom:8px; text-transform:uppercase; letter-spacing:0.06em;">
                  {{{{ article.published_at | date: "%b %d, %Y" }}}}
                </p>
                <h2 style="font-family:{font}; font-size:1.2rem; color:#1a1a1a; font-weight:500; margin-bottom:10px; line-height:1.4;">
                  {{{{ article.title }}}}
                </h2>
                <p style="color:#555; font-size:0.9rem; line-height:1.6; margin-bottom:16px;">
                  {{{{ article.excerpt_or_content | strip_html | truncate: 110 }}}}
                </p>
                <span style="color:{primary}; font-size:0.85rem; font-weight:600; border-bottom:1px solid {primary}; padding-bottom:2px;">
                  Read more →
                </span>
              </div>
            </div>
          </a>
        {{% endfor %}}
      </div>
    {{% else %}}
      <div style="text-align:center; padding:60px 0; color:#888;">
        <p style="font-size:1.1rem;">No posts yet. Check back soon!</p>
      </div>
    {{% endif %}}
  </div>
</div>"""

    def _article_template(self, primary: str, bg: str, font: str) -> str:
        return f"""<div style="background:{bg}; min-height:60vh; padding:60px 20px;">
  <div style="max-width:780px; margin:0 auto;">
    <p style="font-size:0.82rem; color:#888; margin-bottom:32px;">
      <a href="/" style="color:#666; text-decoration:none;">Home</a>
      <span style="margin:0 8px;">›</span>
      <a href="{{{{ blog.url }}}}" style="color:#666; text-decoration:none;">{{{{ blog.title }}}}</a>
      <span style="margin:0 8px;">›</span>
      <span style="color:{primary};">{{{{ article.title }}}}</span>
    </p>
    <header style="margin-bottom:36px;">
      <h1 style="font-family:{font}; font-size:2.2rem; color:#1a1a1a; font-weight:400; line-height:1.3; margin-bottom:16px;">
        {{{{ article.title }}}}
      </h1>
      <div style="display:flex; align-items:center; gap:16px; color:#888; font-size:0.85rem; flex-wrap:wrap;">
        <span>By {{{{ article.author }}}}</span>
        <span>·</span>
        <span>{{{{ article.published_at | date: "%B %d, %Y" }}}}</span>
      </div>
    </header>
    {{% if article.image %}}
      <img src="{{{{ article.image | img_url: '1200x600', crop: 'center' }}}}"
           alt="{{{{ article.image.alt | escape }}}}"
           style="width:100%; border-radius:12px; margin-bottom:40px; display:block; max-height:420px; object-fit:cover;">
    {{% endif %}}
    <style>
      .gb-body h1,.gb-body h2,.gb-body h3{{font-family:{font};color:{primary};font-weight:500;margin-top:1.8em;margin-bottom:0.5em;line-height:1.3;}}
      .gb-body h1{{font-size:1.8rem;}} .gb-body h2{{font-size:1.4rem;}} .gb-body h3{{font-size:1.15rem;}}
      .gb-body p{{margin-bottom:1.2em;line-height:1.8;color:#333;}}
      .gb-body ul,.gb-body ol{{padding-left:1.4em;margin-bottom:1.2em;}}
      .gb-body li{{margin-bottom:0.4em;color:#333;line-height:1.7;}}
      .gb-body strong{{color:{primary};}}
      .gb-body a{{color:{primary};}}
    </style>
    <div class="gb-body" style="font-size:1.05rem;">{{{{ article.content }}}}</div>
    <div style="margin-top:56px; padding-top:32px; border-top:1px solid #ddd; text-align:center;">
      <a href="{{{{ blog.url }}}}" style="display:inline-block; padding:12px 32px; background:{primary}; color:#fff; border-radius:6px; text-decoration:none; font-size:0.9rem; font-weight:600;">
        ← Back to {{{{ blog.title }}}}
      </a>
    </div>
  </div>
</div>"""

    def _page_template(self, primary: str, bg: str, font: str) -> str:
        return f"""<div style="background:{bg}; min-height:60vh; padding:60px 20px;">
  <div style="max-width:860px; margin:0 auto;">
    <style>
      .gb-page h1,.gb-page h2,.gb-page h3{{font-family:{font};color:{primary};font-weight:500;margin-top:1.8em;margin-bottom:0.5em;line-height:1.3;}}
      .gb-page h1{{font-size:2rem;margin-top:0;}} .gb-page h2{{font-size:1.45rem;}} .gb-page h3{{font-size:1.2rem;}}
      .gb-page p{{margin-bottom:1.2em;line-height:1.8;color:#333;font-size:1.05rem;}}
      .gb-page ul,.gb-page ol{{padding-left:1.4em;margin-bottom:1.2em;}}
      .gb-page li{{margin-bottom:0.5em;color:#333;line-height:1.7;font-size:1rem;}}
      .gb-page strong{{color:{primary};}}
      .gb-page a{{color:{primary};}}
      .gb-page dl dt{{font-weight:600;color:{primary};margin-top:1em;}}
      .gb-page dl dd{{margin-left:0;color:#444;line-height:1.7;margin-bottom:0.8em;}}
    </style>
    <div class="gb-page">{{{{ page.content }}}}</div>
  </div>
</div>"""

    # ── Ensure templates exist ─────────────────────────────────────────────

    async def ensure_templates(self, theme_info: dict) -> dict:
        """Create blog.liquid, article.liquid, page.liquid if missing."""
        primary = theme_info.get("primary_color", "#01A551")
        bg = theme_info.get("bg_color", "#f5f0e8")
        font = theme_info.get("font_family", "inherit")
        created = []

        if not theme_info.get("has_blog_template"):
            await self.write_asset("templates/blog.liquid",
                                   self._blog_listing_template(primary, bg, font))
            created.append("templates/blog.liquid")

        if not theme_info.get("has_article_template"):
            await self.write_asset("templates/article.liquid",
                                   self._article_template(primary, bg, font))
            created.append("templates/article.liquid")

        if not theme_info.get("has_page_template"):
            await self.write_asset("templates/page.liquid",
                                   self._page_template(primary, bg, font))
            created.append("templates/page.liquid")

        return {"templates_created": created}

    # ── Content publishing ─────────────────────────────────────────────────

    async def get_or_create_blog(self, title: str = "News") -> int:
        """Get existing blog ID or create one."""
        async with httpx.AsyncClient(timeout=15) as client:
            r = await client.get(f"{self.base}/blogs.json", headers=self.headers)
            r.raise_for_status()
            blogs = r.json().get("blogs", [])
            for b in blogs:
                if b["title"].lower() == title.lower():
                    return b["id"]
            # Create
            r2 = await client.post(f"{self.base}/blogs.json",
                                   headers=self.headers,
                                   json={"blog": {"title": title}})
            r2.raise_for_status()
            return r2.json()["blog"]["id"]

    async def publish_blog_post(
        self, title: str, html: str,
        meta_title: str = "", meta_desc: str = "",
        blog_title: str = "News",
    ) -> dict:
        """Create and publish a blog post. Returns the article URL."""
        blog_id = await self.get_or_create_blog(blog_title)
        article = {
            "title": title,
            "body_html": html,
            "published": True,
            "metafields": [],
        }
        if meta_title:
            article["metafields"].append({
                "namespace": "global", "key": "title_tag",
                "value": meta_title, "type": "single_line_text_field",
            })
        if meta_desc:
            article["metafields"].append({
                "namespace": "global", "key": "description_tag",
                "value": meta_desc, "type": "single_line_text_field",
            })
        async with httpx.AsyncClient(timeout=30) as client:
            r = await client.post(
                f"{self.base}/blogs/{blog_id}/articles.json",
                headers=self.headers,
                json={"article": article},
            )
            r.raise_for_status()
            art = r.json()["article"]
            return {
                "id": art["id"],
                "url": f"https://{self.store}/blogs/news/{art['handle']}",
                "handle": art["handle"],
            }

    async def publish_page(
        self, title: str, html: str,
        meta_title: str = "", meta_desc: str = "",
        handle: str = "",
    ) -> dict:
        """Create and publish a Shopify page. Returns the page URL."""
        page = {
            "title": title,
            "body_html": html,
            "published": True,
        }
        if handle:
            page["handle"] = handle
        if meta_title:
            page["metafields"] = [
                {"namespace": "global", "key": "title_tag",
                 "value": meta_title, "type": "single_line_text_field"},
                {"namespace": "global", "key": "description_tag",
                 "value": meta_desc, "type": "single_line_text_field"},
            ]
        async with httpx.AsyncClient(timeout=30) as client:
            r = await client.post(
                f"{self.base}/pages.json",
                headers=self.headers,
                json={"page": page},
            )
            r.raise_for_status()
            pg = r.json()["page"]
            return {
                "id": pg["id"],
                "url": f"https://{self.store}/pages/{pg['handle']}",
                "handle": pg["handle"],
            }

    async def get_published_pages(self) -> list[dict]:
        """Return all published Shopify pages as [{title, handle, url}]."""
        async with httpx.AsyncClient(timeout=15) as client:
            r = await client.get(
                f"{self.base}/pages.json",
                headers=self.headers,
                params={"published_status": "published", "limit": 100},
            )
            r.raise_for_status()
            pages = r.json().get("pages", [])
            return [
                {"title": p["title"], "handle": p["handle"],
                 "url": f"/pages/{p['handle']}"}
                for p in pages
            ]

    async def inject_nav_links(self, links: list[dict]) -> dict:
        """
        Read the theme's header/nav file, inject new page links, write back.
        links = [{"title": "...", "url": "/pages/..."}]
        Returns {"file": "sections/header.liquid", "injected": 3, "preview": "<snippet>"}
        """
        # Try common nav file locations in order
        candidates = [
            "sections/header.liquid",
            "sections/header-group.liquid",
            "snippets/nav.liquid",
            "snippets/navigation.liquid",
            "layout/theme.liquid",
        ]
        nav_file = None
        nav_content = ""
        for key in candidates:
            content = await self.read_asset(key)
            if content and ("<nav" in content or "<ul" in content) and "<a " in content:
                nav_file = key
                nav_content = content
                break

        if not nav_file:
            raise ValueError("Could not find a navigation file in your theme.")

        # Find the last existing <a href link inside a nav/ul to use as anchor
        # Strategy: find all <li> or nav <a> patterns
        existing_hrefs = re.findall(r'href=["\']([^"\']+)["\']', nav_content)

        # Build the new link snippets matching the style already used
        # Detect if theme uses <li><a> or just <a> pattern
        if "<li>" in nav_content or "<li " in nav_content:
            new_snippets = "\n".join(
                f'          <li><a href="{lnk["url"]}">{lnk["title"]}</a></li>'
                for lnk in links
                if lnk["url"] not in existing_hrefs
            )
            # Insert before the last </ul> in a nav context
            anchor = "</ul>"
        else:
            new_snippets = "\n".join(
                f'        <a href="{lnk["url"]}">{lnk["title"]}</a>'
                for lnk in links
                if lnk["url"] not in existing_hrefs
            )
            anchor = "</nav>"

        if not new_snippets:
            return {"file": nav_file, "injected": 0,
                    "message": "All links already exist in navigation"}

        # Find the last occurrence of the anchor and insert before it
        last_pos = nav_content.rfind(anchor)
        if last_pos == -1:
            # Fallback: append before </header>
            anchor = "</header>"
            last_pos = nav_content.rfind(anchor)
        if last_pos == -1:
            raise ValueError(f"Could not find insertion point in {nav_file}")

        updated = nav_content[:last_pos] + new_snippets + "\n" + nav_content[last_pos:]
        await self.write_asset(nav_file, updated)

        count = len([l for l in links if l["url"] not in existing_hrefs])
        return {
            "file": nav_file,
            "injected": count,
            "links_added": [l["title"] for l in links if l["url"] not in existing_hrefs],
            "message": f"Added {count} link(s) to {nav_file}",
        }

    async def publish_content_item(self, item: dict, store: str) -> dict:
        """
        Route a GeneratedContent item to the right Shopify endpoint.
        item keys: content_type, title, content (HTML), meta_description, target_url
        """
        content_type = item.get("content_type", "")
        title = item.get("title", "")
        html = item.get("content", "")
        meta_title = item.get("meta_title", title)
        meta_desc = item.get("meta_description", "")
        handle = item.get("target_url", "").strip("/").replace(" ", "-")

        # Parse html if it's still a JSON blob
        if html.strip().startswith("{"):
            try:
                parsed = json.loads(html)
                html = parsed.get("html_content", html)
            except Exception:
                pass

        if content_type in ("blog", "blog_post"):
            return await self.publish_blog_post(title, html, meta_title, meta_desc, blog_title="News")
        elif content_type == "local_page":
            # Publish local SEO pages as blog posts under News (same as other content)
            return await self.publish_blog_post(title, html, meta_title, meta_desc, blog_title="News")
        elif content_type == "gbp_post":
            # GBP posts can't go on Shopify — return instructions
            return {"skipped": True, "reason": "GBP posts must be posted on Google Business Profile manually"}
        else:
            # metadata_fix, schema, internal_link — create as draft page for reference
            return await self.publish_page(title, html, meta_title, meta_desc, handle)
