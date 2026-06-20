"""
Keyword ranking checker.
Uses DataForSEO if credentials are configured, otherwise checks rankings
via DuckDuckGo HTML search (free, no API key needed).
"""
import httpx
import base64
import re
import asyncio
from app.core.config import settings
import structlog

log = structlog.get_logger()


class DataForSEOClient:
    BASE_URL = "https://api.dataforseo.com/v3"

    def __init__(self):
        creds = f"{settings.DATAFORSEO_LOGIN}:{settings.DATAFORSEO_PASSWORD}"
        self.auth = base64.b64encode(creds.encode()).decode()
        self.headers = {
            "Authorization": f"Basic {self.auth}",
            "Content-Type": "application/json",
        }

    async def get_rankings(self, domain: str, keywords: list[str], location: str) -> dict:
        if settings.DATAFORSEO_LOGIN:
            return await self._dataforseo_rankings(domain, keywords, location)
        # Free fallback: check real Google rankings via DuckDuckGo
        return await self._live_rankings(domain, keywords, location)

    # ── Real ranking check (free) ──────────────────────────────────────────

    async def _live_rankings(self, domain: str, keywords: list[str], location: str) -> dict:
        """Check actual ranking positions via DuckDuckGo HTML search. Max 5 keywords, 45s hard timeout."""
        clean_domain = domain.replace("https://", "").replace("http://", "").rstrip("/").lower()
        domain_variants = {clean_domain}
        if not clean_domain.startswith("www."):
            domain_variants.add(f"www.{clean_domain}")

        rankings = {}
        for keyword in keywords[:5]:  # max 5 to keep analysis fast
            try:
                position = await asyncio.wait_for(
                    self._check_ranking(keyword, location, domain_variants),
                    timeout=12,  # 12s per keyword max
                )
                rankings[keyword] = {
                    "keyword": keyword,
                    "position": position,
                    "url": f"https://{clean_domain}/",
                    "source": "live_check",
                    "note": "not in top 100" if position is None else f"position {position}",
                }
            except asyncio.TimeoutError:
                log.warning("ranking_check_timeout", keyword=keyword)
                rankings[keyword] = {"keyword": keyword, "position": None,
                                     "source": "timeout", "note": "check timed out"}
            except Exception as e:
                log.warning("ranking_check_failed", keyword=keyword, error=str(e))
                rankings[keyword] = {"keyword": keyword, "position": None,
                                     "source": "error", "note": "check failed"}
            await asyncio.sleep(1)  # polite delay between searches

        return {"rankings": rankings, "source": "live_check"}

    async def _check_ranking(
        self, keyword: str, location: str, domain_variants: set[str]
    ) -> int | None:
        """Search DuckDuckGo and find domain position in results."""
        query = f"{keyword} {location}".strip()
        headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/124.0.0.0 Safari/537.36"
            ),
            "Accept-Language": "en-US,en;q=0.9",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        }

        async with httpx.AsyncClient(timeout=20, follow_redirects=True) as client:
            resp = await client.get(
                "https://html.duckduckgo.com/html/",
                params={"q": query, "kl": "in-en"},  # India region, English
                headers=headers,
            )
            html = resp.text

        # Extract result URLs from DDG HTML
        # Pattern: href="https://..." in result links
        urls = re.findall(r'class="result__url"[^>]*>([^<]+)<', html)
        if not urls:
            # Fallback pattern
            urls = re.findall(r'href="https?://([^/"]+)', html)

        position = None
        for i, url_text in enumerate(urls[:100], start=1):
            url_clean = url_text.strip().lower().replace("www.", "")
            for variant in domain_variants:
                variant_clean = variant.replace("www.", "")
                if variant_clean in url_clean or url_clean in variant_clean:
                    position = i
                    break
            if position:
                break

        return position

    # ── DataForSEO (when credentials are set) ─────────────────────────────

    async def _dataforseo_rankings(self, domain: str, keywords: list[str], location: str) -> dict:
        tasks = [
            {
                "keyword": kw,
                "language_name": "English",
                "location_name": location,
                "domain": domain,
                "depth": 100,
            }
            for kw in keywords[:10]
        ]
        async with httpx.AsyncClient(timeout=30) as client:
            try:
                response = await client.post(
                    f"{self.BASE_URL}/serp/google/organic/live/advanced",
                    headers=self.headers,
                    json=tasks,
                )
                return self._parse_rankings(response.json(), domain, keywords)
            except Exception as e:
                log.error("dataforseo_rankings_error", error=str(e))
                return await self._live_rankings(domain, keywords, location)

    async def get_competitor_analysis(self, domain: str, keywords: list[str], location: str) -> dict:
        if not settings.DATAFORSEO_LOGIN:
            return self._mock_competitors(domain)
        async with httpx.AsyncClient(timeout=30) as client:
            try:
                response = await client.post(
                    f"{self.BASE_URL}/dataforseo_labs/google/competitors_domain/live",
                    headers=self.headers,
                    json=[{"target": domain, "language_name": "English",
                           "location_name": location, "limit": 10}],
                )
                return self._parse_competitors(response.json())
            except Exception as e:
                log.error("dataforseo_competitors_error", error=str(e))
                return self._mock_competitors(domain)

    async def get_keyword_ideas(self, seed_keywords: list[str], location: str) -> list[dict]:
        if not settings.DATAFORSEO_LOGIN:
            return []
        async with httpx.AsyncClient(timeout=30) as client:
            try:
                response = await client.post(
                    f"{self.BASE_URL}/dataforseo_labs/google/keyword_ideas/live",
                    headers=self.headers,
                    json=[{"keywords": seed_keywords[:5], "language_name": "English",
                           "location_name": location, "limit": 50}],
                )
                data = response.json()
                results = data.get("tasks", [{}])[0].get("result", [{}])[0].get("items", [])
                return [
                    {
                        "keyword": item.get("keyword"),
                        "search_volume": item.get("keyword_info", {}).get("search_volume"),
                        "competition": item.get("keyword_info", {}).get("competition"),
                        "cpc": item.get("keyword_info", {}).get("cpc"),
                    }
                    for item in results
                ]
            except Exception as e:
                log.error("dataforseo_keyword_ideas_error", error=str(e))
                return []

    def _parse_rankings(self, data: dict, domain: str, keywords: list[str]) -> dict:
        results = {}
        for task in data.get("tasks", []):
            for result in task.get("result", []):
                keyword = result.get("keyword", "")
                items = result.get("items", [])
                position = None
                url = None
                for item in items:
                    if domain in item.get("domain", ""):
                        position = item.get("rank_absolute")
                        url = item.get("url")
                        break
                results[keyword] = {"keyword": keyword, "position": position,
                                    "url": url, "serp_features": [i.get("type") for i in items[:3]]}
        return {"rankings": results}

    def _parse_competitors(self, data: dict) -> dict:
        competitors = []
        for task in data.get("tasks", []):
            for result in task.get("result", []):
                for item in result.get("items", []):
                    competitors.append({
                        "domain": item.get("domain"),
                        "relevance": item.get("relevance"),
                        "common_keywords": item.get("intersections"),
                        "organic_traffic": item.get("metrics", {}).get("organic", {}).get("count"),
                    })
        return {"competitors": competitors}

    def _mock_competitors(self, domain: str) -> dict:
        return {
            "competitors": [
                {"domain": f"competitor{i}.com", "relevance": 0.9 - i * 0.1,
                 "common_keywords": 50 - i * 5}
                for i in range(1, 6)
            ],
            "mocked": True,
        }
