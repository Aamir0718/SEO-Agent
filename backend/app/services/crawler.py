"""
Website crawler using Playwright for JS-rendered pages + BeautifulSoup for parsing.
"""
from playwright.async_api import async_playwright
from bs4 import BeautifulSoup
from urllib.parse import urljoin, urlparse
import asyncio
import re
from typing import Optional
import structlog

log = structlog.get_logger()


class WebCrawler:
    def __init__(self):
        self.visited: set[str] = set()
        self.pages: list[dict] = []

    async def crawl(self, start_url: str, max_pages: int = 50) -> dict:
        self.visited.clear()
        self.pages.clear()
        domain = urlparse(start_url).netloc

        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=True)
            context = await browser.new_context(
                user_agent="Mozilla/5.0 (compatible; AamirSEOBot/1.0)",
                viewport={"width": 1920, "height": 1080},
            )
            page = await context.new_page()

            queue = [start_url]
            while queue and len(self.pages) < max_pages:
                url = queue.pop(0)
                if url in self.visited:
                    continue
                self.visited.add(url)

                try:
                    data = await self._crawl_page(page, url, domain)
                    if data:
                        self.pages.append(data)
                        # Add new links to queue
                        for link in data.get("internal_links", []):
                            if link not in self.visited and len(queue) < max_pages * 2:
                                queue.append(link)
                    await asyncio.sleep(0.5)
                except Exception as e:
                    log.warning("crawl_error", url=url, error=str(e))

            await browser.close()

        return self._compile_results(start_url, domain)

    async def _crawl_page(self, page, url: str, domain: str) -> Optional[dict]:
        try:
            response = await page.goto(url, wait_until="domcontentloaded", timeout=15000)
            if not response or response.status >= 400:
                return None

            content = await page.content()
            soup = BeautifulSoup(content, "lxml")

            title = self._get_text(soup.find("title"))
            meta_desc = ""
            meta_tag = soup.find("meta", attrs={"name": "description"})
            if meta_tag:
                meta_desc = meta_tag.get("content", "")

            h1s = [self._get_text(h) for h in soup.find_all("h1")]
            h2s = [self._get_text(h) for h in soup.find_all("h2")]
            h3s = [self._get_text(h) for h in soup.find_all("h3")]

            # Word count (visible text)
            body_text = soup.get_text(separator=" ", strip=True)
            word_count = len(body_text.split())

            # Images without alt
            images = soup.find_all("img")
            images_without_alt = [
                img.get("src", "") for img in images
                if not img.get("alt")
            ]

            # Internal links
            links = []
            for a in soup.find_all("a", href=True):
                href = a["href"]
                full_url = urljoin(url, href)
                parsed = urlparse(full_url)
                if parsed.netloc == domain and parsed.scheme in ("http", "https"):
                    clean = f"{parsed.scheme}://{parsed.netloc}{parsed.path}"
                    if clean not in links:
                        links.append(clean)

            # Schema markup
            schemas = []
            for script in soup.find_all("script", type="application/ld+json"):
                try:
                    import json
                    schemas.append(json.loads(script.string or "{}"))
                except Exception:
                    pass

            # Canonical
            canonical = ""
            canon_tag = soup.find("link", attrs={"rel": "canonical"})
            if canon_tag:
                canonical = canon_tag.get("href", "")

            # Robots meta
            robots = ""
            robots_tag = soup.find("meta", attrs={"name": "robots"})
            if robots_tag:
                robots = robots_tag.get("content", "")

            # Page load time approximation
            load_time = await page.evaluate("() => performance.timing.loadEventEnd - performance.timing.navigationStart")

            return {
                "url": url,
                "status_code": response.status,
                "title": title,
                "meta_description": meta_desc,
                "h1": h1s,
                "h2": h2s,
                "h3": h3s,
                "word_count": word_count,
                "internal_links": links[:50],
                "images_without_alt": images_without_alt[:20],
                "schema_markup": schemas,
                "canonical": canonical,
                "robots_meta": robots,
                "load_time_ms": load_time,
                "has_schema": len(schemas) > 0,
            }
        except Exception as e:
            log.warning("page_crawl_error", url=url, error=str(e))
            return None

    def _get_text(self, tag) -> str:
        if tag is None:
            return ""
        return tag.get_text(strip=True)

    def _compile_results(self, start_url: str, domain: str) -> dict:
        total_pages = len(self.pages)
        if not total_pages:
            return {"error": "No pages crawled", "url": start_url}

        missing_titles = [p["url"] for p in self.pages if not p.get("title")]
        missing_meta = [p["url"] for p in self.pages if not p.get("meta_description")]
        missing_h1 = [p["url"] for p in self.pages if not p.get("h1")]
        duplicate_titles = self._find_duplicates([p.get("title", "") for p in self.pages])
        slow_pages = [p["url"] for p in self.pages if p.get("load_time_ms", 0) > 3000]
        pages_without_schema = [p["url"] for p in self.pages if not p.get("has_schema")]
        all_images_missing_alt = sum(len(p.get("images_without_alt", [])) for p in self.pages)

        return {
            "domain": domain,
            "start_url": start_url,
            "pages_crawled": total_pages,
            "pages": self.pages,
            "summary": {
                "total_pages": total_pages,
                "missing_titles": missing_titles,
                "missing_meta_descriptions": missing_meta,
                "missing_h1": missing_h1,
                "duplicate_titles": duplicate_titles,
                "slow_pages": slow_pages,
                "pages_without_schema": pages_without_schema,
                "total_images_missing_alt": all_images_missing_alt,
            },
        }

    def _find_duplicates(self, items: list[str]) -> list[str]:
        seen = {}
        for item in items:
            if item:
                seen[item] = seen.get(item, 0) + 1
        return [k for k, v in seen.items() if v > 1]
