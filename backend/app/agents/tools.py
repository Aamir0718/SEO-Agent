from langchain_core.tools import tool
from typing import Any
import httpx
import json


@tool
async def crawl_website(url: str, max_pages: int = 50) -> dict:
    """Crawl a website and extract SEO-relevant data: titles, meta descriptions,
    headings, content, internal links, images, page speed signals."""
    from app.services.crawler import WebCrawler
    crawler = WebCrawler()
    return await crawler.crawl(url, max_pages=max_pages)


@tool
async def analyze_seo(crawl_data: dict, keywords: list[str]) -> dict:
    """Perform deep SEO analysis on crawled website data against target keywords.
    Returns issues, scores, opportunities, and prioritized recommendations."""
    from app.services.seo_analyzer import SEOAnalyzer
    analyzer = SEOAnalyzer()
    return analyzer.analyze(crawl_data, keywords)


@tool
async def get_keyword_rankings(domain: str, keywords: list[str], location: str) -> dict:
    """Fetch current keyword rankings for a domain from DataForSEO.
    Returns position, URL, search volume, SERP features."""
    from app.services.dataforseo import DataForSEOClient
    client = DataForSEOClient()
    return await client.get_rankings(domain, keywords, location)


@tool
async def analyze_competitors(domain: str, keywords: list[str], location: str) -> dict:
    """Identify top competitors for given keywords and analyze their SEO strategies.
    Returns competitor domains, their rankings, content gaps, and link profiles."""
    from app.services.dataforseo import DataForSEOClient
    client = DataForSEOClient()
    return await client.get_competitor_analysis(domain, keywords, location)


@tool
async def generate_local_seo_page(
    business_name: str,
    business_type: str,
    city: str,
    area: str,
    keywords: list[str],
    gbp_info: dict,
) -> dict:
    """Generate a complete local SEO landing page with optimized content,
    schema markup, meta tags, and internal linking suggestions."""
    from app.services.content_generator import ContentGenerator
    gen = ContentGenerator()
    return await gen.generate_local_page(business_name, business_type, city, area, keywords, gbp_info)


@tool
async def generate_blog_post(
    topic: str,
    keywords: list[str],
    business_type: str,
    city: str,
    word_count: int = 1500,
) -> dict:
    """Generate an SEO-optimized blog post with proper structure, headings,
    keyword placement, internal link suggestions, and meta tags."""
    from app.services.content_generator import ContentGenerator
    gen = ContentGenerator()
    return await gen.generate_blog(topic, keywords, business_type, city, word_count)


@tool
async def generate_schema_markup(page_data: dict, business_type: str, gbp_info: dict) -> dict:
    """Generate JSON-LD schema markup for a page. Supports LocalBusiness,
    FAQPage, Article, BreadcrumbList, and Service schema types."""
    from app.services.schema_generator import SchemaGenerator
    gen = SchemaGenerator()
    return gen.generate(page_data, business_type, gbp_info)


@tool
async def optimize_metadata(pages: list[dict], keywords: list[str]) -> list[dict]:
    """Analyze and rewrite title tags and meta descriptions for better CTR
    and keyword targeting. Returns optimized metadata for each page."""
    from app.services.metadata_optimizer import MetadataOptimizer
    opt = MetadataOptimizer()
    return await opt.optimize(pages, keywords)


@tool
async def suggest_internal_links(crawl_data: dict, target_page: str, keywords: list[str]) -> list[dict]:
    """Analyze site structure and suggest internal linking opportunities
    to strengthen page authority and keyword relevance."""
    from app.services.internal_linking import InternalLinkingEngine
    engine = InternalLinkingEngine()
    return engine.suggest(crawl_data, target_page, keywords)


@tool
async def generate_gbp_posts(
    business_name: str,
    business_type: str,
    city: str,
    keywords: list[str],
    count: int = 5,
) -> list[dict]:
    """Generate Google Business Profile post content optimized for local SEO.
    Returns posts with text, call-to-action, and posting schedule."""
    from app.services.content_generator import ContentGenerator
    gen = ContentGenerator()
    return await gen.generate_gbp_posts(business_name, business_type, city, keywords, count)


@tool
async def execute_on_website(action: dict, project_id: int) -> dict:
    """Execute an SEO action directly on a website using browser automation
    or CMS API. Supports Shopify, WordPress, and custom sites."""
    from app.services.execution_engine import ExecutionEngine
    engine = ExecutionEngine()
    return await engine.execute(action, project_id)
