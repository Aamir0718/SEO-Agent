from groq import AsyncGroq
from app.core.config import settings
import json


class MetadataOptimizer:
    def __init__(self):
        self.client = AsyncGroq(api_key=settings.GROQ_API_KEY)

    async def optimize(self, pages: list[dict], keywords: list[str]) -> list[dict]:
        optimized = []
        for page in pages[:20]:
            result = await self._optimize_page(page, keywords)
            optimized.append(result)
        return optimized

    async def _optimize_page(self, page: dict, keywords: list[str]) -> dict:
        prompt = f"""Optimize the title tag and meta description for this page:

URL: {page.get('url')}
Current Title: {page.get('title', 'None')}
Current Meta Description: {page.get('meta_description', 'None')}
H1: {page.get('h1', ['None'])[0] if page.get('h1') else 'None'}
H2s: {', '.join(page.get('h2', [])[:3])}
Target Keywords: {', '.join(keywords[:5])}
Word Count: {page.get('word_count', 0)}

Rules:
- Title: 50-60 chars, primary keyword near start, brand name at end if space
- Meta: 150-160 chars, include keyword, compelling CTA, no truncation
- Make them click-worthy and search-intent aligned

Return JSON only, no extra text:
{{
  "url": "...",
  "optimized_title": "...",
  "optimized_meta_description": "...",
  "title_length": 55,
  "meta_length": 155,
  "primary_keyword_used": "...",
  "improvement_notes": "..."
}}"""

        response = await self.client.chat.completions.create(
            model=settings.GROQ_FAST_MODEL,   # use fast 8B model for quick metadata tasks
            max_tokens=500,
            messages=[{"role": "user", "content": prompt}],
        )

        content = response.choices[0].message.content or ""
        try:
            start = content.find("{")
            end = content.rfind("}") + 1
            return json.loads(content[start:end])
        except Exception:
            return {
                "url": page.get("url"),
                "optimized_title": page.get("title"),
                "optimized_meta_description": page.get("meta_description"),
            }
