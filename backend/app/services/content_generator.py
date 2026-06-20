"""
AI-powered content generator — produces clean Shopify-compatible HTML.
Uses Groq fast model (llama-3.1-8b-instant) — 500K tokens/day free tier.
All HTML is semantic-only (h1/h2/p/ul/li) so it inherits ANY theme's CSS.
"""
from groq import AsyncGroq
from app.core.config import settings
import json
import re
import asyncio


class ContentGenerator:
    def __init__(self):
        self.client = AsyncGroq(api_key=settings.GROQ_API_KEY)
        self.model = settings.GROQ_FAST_MODEL  # llama-3.1-8b-instant — 500K/day

    # ─── Core LLM call ────────────────────────────────────────────────────

    async def _call_groq(self, prompt: str, max_tokens: int = 3000) -> str:
        """Call Groq with retry on rate limit."""
        for attempt in range(3):
            try:
                response = await self.client.chat.completions.create(
                    model=self.model,
                    max_tokens=max_tokens,
                    messages=[{"role": "user", "content": prompt}],
                    temperature=0.7,
                )
                return response.choices[0].message.content or ""
            except Exception as e:
                err = str(e)
                if "429" in err or "rate_limit" in err.lower():
                    wait = 60 * (attempt + 1)
                    m = re.search(r"try again in ([\d.]+)m", err)
                    s = re.search(r"try again in ([\d.]+)s", err)
                    if m:
                        wait = int(float(m.group(1)) * 60) + 10
                    elif s:
                        wait = int(float(s.group(1))) + 5
                    if attempt < 2:
                        await asyncio.sleep(min(wait, 120))
                        continue
                raise
        return ""

    def _parse_two_section(self, raw: str) -> tuple[dict, str]:
        """
        Parse response that uses ---META--- / ---HTML--- separator.
        Returns (meta_dict, html_string).
        """
        meta: dict = {}
        html = ""

        if "---META---" in raw and "---HTML---" in raw:
            parts = raw.split("---HTML---", 1)
            meta_part = parts[0].replace("---META---", "").strip()
            html = parts[1].strip()
            # strip code fences from meta
            meta_part = re.sub(r"```(?:json)?", "", meta_part).strip()
            try:
                start = meta_part.find("{")
                end = meta_part.rfind("}") + 1
                if start != -1:
                    meta = json.loads(meta_part[start:end])
            except Exception:
                pass
        else:
            # Fallback: everything is HTML
            html = raw.strip()

        # Strip any accidental markdown from the HTML
        html = re.sub(r"^```html?\s*", "", html, flags=re.IGNORECASE)
        html = re.sub(r"\s*```$", "", html).strip()

        return meta, html

    def _extract_json_array(self, text: str) -> list:
        """Safely extract first JSON array from a response."""
        text = re.sub(r"```(?:json)?", "", text).strip()
        # Try direct parse first
        start = text.find("[")
        end = text.rfind("]") + 1
        if start == -1 or end == 0:
            return []
        try:
            return json.loads(text[start:end])
        except Exception:
            return []

    # ─── Local SEO Page ────────────────────────────────────────────────────

    async def generate_local_page(
        self,
        business_name: str,
        business_type: str,
        city: str,
        area: str,
        keywords: list,
        gbp_info: dict,
    ) -> dict:
        """
        Returns dict with html_content, meta_title, meta_description, slug.
        HTML uses only semantic tags — safe for any Shopify theme.
        """
        kw_list = ", ".join(keywords[:5])
        phone = (gbp_info or {}).get("phone", "")

        prompt = f"""You are a local SEO copywriter creating content for a Shopify store.

BUSINESS: {business_name}
TYPE: {business_type}
CITY: {city}
AREA: {area}
KEYWORDS: {kw_list}
PHONE: {phone}

Write a 700-900 word local SEO page. Use ONLY these HTML tags: h1, h2, h3, p, ul, li, strong.
NO divs, NO inline styles, NO CSS classes. Plain semantic HTML only.

Respond in EXACTLY this format — do not deviate:

---META---
{{
  "meta_title": "Best {business_type} in {area} {city} | {business_name}",
  "meta_description": "150-160 char description with CTA",
  "slug": "url-slug-here"
}}
---HTML---
<h1>Your H1 Here</h1>
<p>Content here...</p>"""

        raw = await self._call_groq(prompt, max_tokens=3000)
        meta, html = self._parse_two_section(raw)

        return {
            "title": meta.get("meta_title", f"{business_type} in {area}, {city}"),
            "meta_title": meta.get("meta_title", f"Best {business_type} in {area}, {city} | {business_name}"),
            "meta_description": meta.get("meta_description", f"Looking for the best {business_type} in {area}? {business_name} is your trusted local choice in {city}. Call {phone} today."),
            "html_content": html or f"<h1>{business_type} in {area}, {city}</h1><p>Contact {business_name} at {phone}.</p>",
            "slug": meta.get("slug", f"{area.lower().replace(' ', '-')}-{city.lower().replace(' ', '-')}"),
        }

    # ─── Blog Post ─────────────────────────────────────────────────────────

    async def generate_blog(
        self,
        topic: str,
        keywords: list,
        business_type: str,
        city: str,
        word_count: int = 800,
    ) -> dict:
        primary_kw = keywords[0] if keywords else topic
        related_kw = ", ".join(keywords[1:4]) if len(keywords) > 1 else ""

        prompt = f"""You are an SEO content writer for a Shopify store.

TOPIC: {topic}
PRIMARY KEYWORD: {primary_kw}
RELATED: {related_kw}
BUSINESS: {business_type} in {city}
TARGET WORDS: {word_count}

Write the blog post. Use ONLY: h1, h2, h3, p, ul, li, strong, em.
NO divs, NO inline styles, NO CSS classes. Plain semantic HTML only.

Respond in EXACTLY this format:

---META---
{{
  "meta_title": "55-60 char blog title",
  "meta_description": "150-160 char summary with CTA",
  "slug": "url-slug"
}}
---HTML---
<h1>Blog Title Here</h1>
<p>Introduction...</p>"""

        raw = await self._call_groq(prompt, max_tokens=3000)
        meta, html = self._parse_two_section(raw)

        return {
            "title": meta.get("meta_title", topic),
            "meta_title": meta.get("meta_title", topic[:60]),
            "meta_description": meta.get("meta_description", ""),
            "html_content": html or f"<h1>{topic}</h1>",
            "slug": meta.get("slug", topic.lower().replace(" ", "-")[:60]),
        }

    # ─── GBP Posts ─────────────────────────────────────────────────────────

    async def generate_gbp_posts(
        self,
        business_name: str,
        business_type: str,
        city: str,
        keywords: list,
        count: int = 5,
    ) -> list:
        kw_list = ", ".join(keywords[:5])

        prompt = f"""Create {count} Google Business Profile posts.

BUSINESS: {business_name}
TYPE: {business_type}
CITY: {city}
KEYWORDS: {kw_list}

Each post: 150-250 words, engaging, local keywords, clear CTA, sounds human.

Return ONLY a valid JSON array, no code fences, no explanation:
[
  {{
    "type": "WHAT'S_NEW",
    "text": "Post text here...",
    "call_to_action": {{"action_type": "CALL", "url": ""}},
    "best_post_time": "Tuesday 10am",
    "keywords_used": ["kw1", "kw2"]
  }}
]"""

        raw = await self._call_groq(prompt, max_tokens=2500)
        posts = self._extract_json_array(raw)

        if posts:
            return posts
        return [{
            "type": "WHAT'S_NEW",
            "text": f"Visit {business_name} in {city} for the best {business_type} experience! We have a wide selection to suit every need. Call us today.",
            "call_to_action": {"action_type": "CALL", "url": ""},
            "best_post_time": "Tuesday 10am",
            "keywords_used": keywords[:3],
        }]

    # ─── Meta Tags ─────────────────────────────────────────────────────────

    async def generate_meta_tags(
        self,
        pages: list,
        business_name: str,
        keywords: list,
    ) -> list:
        kw_list = ", ".join(keywords[:5])
        pages_text = "\n".join([
            f"- URL: {p.get('url', '')} | Title: {p.get('title', 'none')}"
            for p in (pages or [])[:10]
        ]) or f"- Homepage of {business_name}"

        prompt = f"""Create optimized Shopify meta tags.

BUSINESS: {business_name}
KEYWORDS: {kw_list}

PAGES:
{pages_text}

Rules: title 50-60 chars, description 150-160 chars, include keyword, CTA in description.

Return ONLY a valid JSON array, no code fences:
[
  {{
    "url": "page url",
    "meta_title": "optimized title here",
    "meta_description": "optimized description with CTA"
  }}
]"""

        raw = await self._call_groq(prompt, max_tokens=2000)
        return self._extract_json_array(raw) or []
