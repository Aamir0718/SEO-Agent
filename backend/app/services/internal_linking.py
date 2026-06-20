from collections import defaultdict
import re


class InternalLinkingEngine:
    def suggest(self, crawl_data: dict, target_page: str, keywords: list[str]) -> list[dict]:
        pages = crawl_data.get("pages", [])
        target = next((p for p in pages if p["url"] == target_page), None)
        suggestions = []

        if not target:
            return suggestions

        for page in pages:
            if page["url"] == target_page:
                continue

            relevance_score = self._calculate_relevance(page, keywords)
            if relevance_score > 0:
                anchor_text = self._suggest_anchor(page, keywords)
                suggestions.append({
                    "source_page": page["url"],
                    "target_page": target_page,
                    "anchor_text": anchor_text,
                    "relevance_score": relevance_score,
                    "placement_suggestion": self._suggest_placement(page),
                })

        suggestions.sort(key=lambda x: x["relevance_score"], reverse=True)
        return suggestions[:15]

    def _calculate_relevance(self, page: dict, keywords: list[str]) -> float:
        score = 0.0
        text = " ".join([
            page.get("title", ""),
            " ".join(page.get("h1", [])),
            " ".join(page.get("h2", [])),
        ]).lower()

        for kw in keywords:
            if kw.lower() in text:
                score += 1.0

        if page.get("word_count", 0) > 500:
            score += 0.5

        return score

    def _suggest_anchor(self, page: dict, keywords: list[str]) -> str:
        for kw in keywords:
            h1 = page.get("h1", [""])[0].lower() if page.get("h1") else ""
            if kw.lower() in h1:
                return kw
        return page.get("title", "Learn More")[:50]

    def _suggest_placement(self, page: dict) -> str:
        h2s = page.get("h2", [])
        if h2s:
            return f'Within the section "{h2s[0]}"'
        return "In the body content, naturally within a relevant paragraph"
