"""
SEO Analyzer — scores pages, identifies issues, finds opportunities.
"""
from dataclasses import dataclass
from typing import Any


@dataclass
class SEOIssue:
    severity: str  # critical | warning | info
    category: str
    title: str
    description: str
    affected_urls: list[str]
    fix: str


class SEOAnalyzer:
    def analyze(self, crawl_data: dict, keywords: list[str]) -> dict:
        pages = crawl_data.get("pages", [])
        summary = crawl_data.get("summary", {})
        issues = []
        opportunities = []

        # Technical Issues
        issues.extend(self._check_titles(summary, pages))
        issues.extend(self._check_meta_descriptions(summary, pages))
        issues.extend(self._check_headings(summary, pages))
        issues.extend(self._check_schema(summary, pages))
        issues.extend(self._check_speed(summary, pages))
        issues.extend(self._check_images(summary, pages))

        # Keyword Analysis
        keyword_issues, keyword_opps = self._analyze_keywords(pages, keywords)
        issues.extend(keyword_issues)
        opportunities.extend(keyword_opps)

        # Internal Linking
        link_issues, link_opps = self._analyze_internal_linking(pages)
        issues.extend(link_issues)
        opportunities.extend(link_opps)

        # Score calculation
        score = self._calculate_score(issues, len(pages))

        return {
            "score": score,
            "total_pages": len(pages),
            "issues": [self._issue_to_dict(i) for i in issues],
            "opportunities": opportunities,
            "issue_counts": {
                "critical": sum(1 for i in issues if i.severity == "critical"),
                "warning": sum(1 for i in issues if i.severity == "warning"),
                "info": sum(1 for i in issues if i.severity == "info"),
            },
            "categories": self._group_by_category(issues),
        }

    def _check_titles(self, summary: dict, pages: list) -> list[SEOIssue]:
        issues = []
        missing = summary.get("missing_titles", [])
        if missing:
            issues.append(SEOIssue(
                severity="critical",
                category="on_page",
                title="Missing Title Tags",
                description=f"{len(missing)} pages are missing title tags.",
                affected_urls=missing,
                fix="Add unique, descriptive title tags (50-60 characters) to each page.",
            ))

        duplicates = summary.get("duplicate_titles", [])
        if duplicates:
            issues.append(SEOIssue(
                severity="warning",
                category="on_page",
                title="Duplicate Title Tags",
                description=f"{len(duplicates)} duplicate title tags found.",
                affected_urls=[],
                fix="Ensure every page has a unique title tag that describes its specific content.",
            ))

        # Title length issues
        too_long = [p["url"] for p in pages if len(p.get("title", "")) > 60]
        too_short = [p["url"] for p in pages if 0 < len(p.get("title", "")) < 30]
        if too_long:
            issues.append(SEOIssue(
                severity="warning",
                category="on_page",
                title="Title Tags Too Long",
                description=f"{len(too_long)} pages have titles over 60 characters (will be truncated in SERPs).",
                affected_urls=too_long,
                fix="Shorten title tags to 50-60 characters while keeping primary keyword near the start.",
            ))
        return issues

    def _check_meta_descriptions(self, summary: dict, pages: list) -> list[SEOIssue]:
        issues = []
        missing = summary.get("missing_meta_descriptions", [])
        if missing:
            issues.append(SEOIssue(
                severity="warning",
                category="on_page",
                title="Missing Meta Descriptions",
                description=f"{len(missing)} pages lack meta descriptions.",
                affected_urls=missing,
                fix="Write compelling meta descriptions (150-160 chars) with primary keyword and a clear CTA.",
            ))

        too_long = [p["url"] for p in pages if len(p.get("meta_description", "")) > 160]
        if too_long:
            issues.append(SEOIssue(
                severity="info",
                category="on_page",
                title="Meta Descriptions Too Long",
                description=f"{len(too_long)} pages have meta descriptions over 160 characters.",
                affected_urls=too_long,
                fix="Trim meta descriptions to 150-160 characters to prevent truncation.",
            ))
        return issues

    def _check_headings(self, summary: dict, pages: list) -> list[SEOIssue]:
        issues = []
        missing_h1 = summary.get("missing_h1", [])
        if missing_h1:
            issues.append(SEOIssue(
                severity="critical",
                category="on_page",
                title="Missing H1 Tags",
                description=f"{len(missing_h1)} pages are missing H1 tags.",
                affected_urls=missing_h1,
                fix="Add a single, keyword-rich H1 tag to every page.",
            ))

        multiple_h1 = [p["url"] for p in pages if len(p.get("h1", [])) > 1]
        if multiple_h1:
            issues.append(SEOIssue(
                severity="warning",
                category="on_page",
                title="Multiple H1 Tags",
                description=f"{len(multiple_h1)} pages have more than one H1 tag.",
                affected_urls=multiple_h1,
                fix="Use only one H1 per page. Convert additional H1s to H2s.",
            ))
        return issues

    def _check_schema(self, summary: dict, pages: list) -> list[SEOIssue]:
        without_schema = summary.get("pages_without_schema", [])
        if len(without_schema) > len(pages) * 0.5:
            return [SEOIssue(
                severity="warning",
                category="schema",
                title="Missing Schema Markup",
                description=f"{len(without_schema)} pages lack structured data.",
                affected_urls=without_schema[:10],
                fix="Add LocalBusiness, Service, and BreadcrumbList schema to key pages.",
            )]
        return []

    def _check_speed(self, summary: dict, pages: list) -> list[SEOIssue]:
        slow = summary.get("slow_pages", [])
        if slow:
            return [SEOIssue(
                severity="warning",
                category="technical",
                title="Slow Page Load Times",
                description=f"{len(slow)} pages take over 3 seconds to load.",
                affected_urls=slow,
                fix="Optimize images, enable caching, minify CSS/JS, use a CDN.",
            )]
        return []

    def _check_images(self, summary: dict, pages: list) -> list[SEOIssue]:
        total_missing = summary.get("total_images_missing_alt", 0)
        if total_missing > 0:
            return [SEOIssue(
                severity="warning",
                category="accessibility",
                title="Images Missing Alt Text",
                description=f"{total_missing} images across the site lack alt text.",
                affected_urls=[],
                fix="Add descriptive alt text to all images. Include keywords naturally where relevant.",
            )]
        return []

    def _analyze_keywords(self, pages: list, keywords: list[str]) -> tuple[list, list]:
        issues, opportunities = [], []
        if not keywords:
            return issues, opportunities

        for keyword in keywords[:10]:
            kw_lower = keyword.lower()
            pages_with_kw = [
                p for p in pages
                if kw_lower in p.get("title", "").lower()
                or kw_lower in p.get("meta_description", "").lower()
                or any(kw_lower in h.lower() for h in p.get("h1", []))
            ]

            if not pages_with_kw:
                opportunities.append({
                    "type": "keyword_gap",
                    "keyword": keyword,
                    "description": f'No pages are optimized for "{keyword}"',
                    "recommendation": f'Create a dedicated page targeting "{keyword}" with proper on-page optimization.',
                    "impact": "high",
                })

        return issues, opportunities

    def _analyze_internal_linking(self, pages: list) -> tuple[list, list]:
        issues, opportunities = [], []
        if len(pages) < 2:
            return issues, opportunities

        all_urls = {p["url"] for p in pages}
        link_counts = {url: 0 for url in all_urls}

        for page in pages:
            for link in page.get("internal_links", []):
                if link in link_counts:
                    link_counts[link] += 1

        orphan_pages = [url for url, count in link_counts.items() if count == 0]
        if orphan_pages:
            issues.append(SEOIssue(
                severity="warning",
                category="internal_linking",
                title="Orphan Pages",
                description=f"{len(orphan_pages)} pages have no internal links pointing to them.",
                affected_urls=orphan_pages[:10],
                fix="Add internal links from relevant pages to these orphan pages.",
            ))

        if len(pages) > 10:
            opportunities.append({
                "type": "internal_linking",
                "description": "Internal linking structure can be improved for better PageRank distribution.",
                "recommendation": "Create a hub-and-spoke internal linking structure with pillar pages.",
                "impact": "medium",
            })

        return issues, opportunities

    def _calculate_score(self, issues: list[SEOIssue], total_pages: int) -> float:
        score = 100.0
        for issue in issues:
            if issue.severity == "critical":
                score -= 15
            elif issue.severity == "warning":
                score -= 7
            else:
                score -= 2
        return max(0.0, min(100.0, score))

    def _issue_to_dict(self, issue: SEOIssue) -> dict:
        return {
            "severity": issue.severity,
            "category": issue.category,
            "title": issue.title,
            "description": issue.description,
            "affected_urls": issue.affected_urls,
            "fix": issue.fix,
        }

    def _group_by_category(self, issues: list[SEOIssue]) -> dict:
        cats = {}
        for issue in issues:
            cats.setdefault(issue.category, []).append(self._issue_to_dict(issue))
        return cats
