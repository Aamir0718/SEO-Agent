"""
JSON-LD schema markup generator for local businesses.
"""
import json


class SchemaGenerator:
    def generate(self, page_data: dict, business_type: str, gbp_info: dict) -> dict:
        schemas = []

        # Always generate LocalBusiness
        schemas.append(self._local_business(gbp_info, business_type))

        # BreadcrumbList for non-homepage
        url = page_data.get("url", "")
        if url and url.rstrip("/").count("/") > 2:
            schemas.append(self._breadcrumb(url, page_data.get("title", "")))

        # FAQ if h2s suggest FAQ content
        h2s = page_data.get("h2", [])
        faq_h2s = [h for h in h2s if "?" in h]
        if len(faq_h2s) >= 2:
            schemas.append(self._faq_schema(faq_h2s))

        # WebPage
        schemas.append(self._webpage(page_data))

        return {
            "schemas": schemas,
            "combined_script": "\n".join([
                f'<script type="application/ld+json">\n{json.dumps(s, indent=2)}\n</script>'
                for s in schemas
            ]),
        }

    def _local_business(self, gbp_info: dict, business_type: str) -> dict:
        schema = {
            "@context": "https://schema.org",
            "@type": "LocalBusiness",
            "name": gbp_info.get("name", ""),
            "description": gbp_info.get("description", ""),
            "url": gbp_info.get("website", ""),
            "telephone": gbp_info.get("phone", ""),
            "priceRange": gbp_info.get("price_range", "$$"),
        }

        address = gbp_info.get("address", {})
        if address:
            schema["address"] = {
                "@type": "PostalAddress",
                "streetAddress": address.get("street", ""),
                "addressLocality": address.get("city", ""),
                "addressRegion": address.get("state", ""),
                "postalCode": address.get("postal_code", ""),
                "addressCountry": address.get("country", "IN"),
            }

        hours = gbp_info.get("hours", {})
        if hours:
            schema["openingHoursSpecification"] = [
                {
                    "@type": "OpeningHoursSpecification",
                    "dayOfWeek": day,
                    "opens": times.get("open", "09:00"),
                    "closes": times.get("close", "18:00"),
                }
                for day, times in hours.items()
            ]

        rating = gbp_info.get("rating")
        if rating:
            schema["aggregateRating"] = {
                "@type": "AggregateRating",
                "ratingValue": rating.get("value", 4.5),
                "reviewCount": rating.get("count", 0),
            }

        geo = gbp_info.get("geo", {})
        if geo:
            schema["geo"] = {
                "@type": "GeoCoordinates",
                "latitude": geo.get("lat"),
                "longitude": geo.get("lng"),
            }

        return schema

    def _breadcrumb(self, url: str, title: str) -> dict:
        from urllib.parse import urlparse
        parsed = urlparse(url)
        parts = [p for p in parsed.path.split("/") if p]
        items = [{"@type": "ListItem", "position": 1, "name": "Home", "item": f"{parsed.scheme}://{parsed.netloc}/"}]
        current = f"{parsed.scheme}://{parsed.netloc}"
        for i, part in enumerate(parts):
            current += f"/{part}"
            name = part.replace("-", " ").title()
            if i == len(parts) - 1:
                name = title or name
            items.append({"@type": "ListItem", "position": i + 2, "name": name, "item": current})

        return {"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": items}

    def _faq_schema(self, questions: list[str]) -> dict:
        return {
            "@context": "https://schema.org",
            "@type": "FAQPage",
            "mainEntity": [
                {
                    "@type": "Question",
                    "name": q,
                    "acceptedAnswer": {
                        "@type": "Answer",
                        "text": f"Please contact us for detailed information about {q.lower().replace('?', '')}."
                    }
                }
                for q in questions
            ]
        }

    def _webpage(self, page_data: dict) -> dict:
        return {
            "@context": "https://schema.org",
            "@type": "WebPage",
            "name": page_data.get("title", ""),
            "description": page_data.get("meta_description", ""),
            "url": page_data.get("url", ""),
        }
