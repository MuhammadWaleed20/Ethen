from urllib.parse import urljoin
from bs4 import BeautifulSoup, Tag


def _clean_text(value: str | None) -> str:
    if not value:
        return ""
    return " ".join(value.split()).strip()


def extract_semantic_cards(
    html: str,
    base_url: str,
    container_selector: str = "article, li, [role='article']",
    keyword_filter: str | None = None,
    limit: int = 100,
) -> list[dict]:
    """Extract resilient records from semantic containers without brittle style classes."""
    soup = BeautifulSoup(html or "", "html.parser")
    candidates: list[Tag] = soup.select(container_selector)

    # Fallback: if no semantic containers match, inspect links inside main content
    if not candidates:
        scope = soup.select_one("main") or soup
        candidates = scope.find_all("a", href=True)

    records: list[dict] = []
    seen_keys: set[str] = set()
    kw = keyword_filter.lower().strip() if keyword_filter else None

    for el in candidates:
        link_el = el if (el.name == "a" and el.get("href")) else el.find("a", href=True)
        heading_el = el.find(["h1", "h2", "h3", "h4"]) or link_el

        title = _clean_text(heading_el.get_text(" ", strip=True) if heading_el else "")
        raw_href = _clean_text(link_el.get("href") if link_el else "")
        href = urljoin(base_url, raw_href) if raw_href else ""
        block_text = _clean_text(el.get_text(" ", strip=True))

        combined = f"{title} {block_text}".lower()
        if kw and kw not in combined:
            continue

        dedup_key = href or title.lower()
        if not dedup_key or dedup_key in seen_keys:
            continue

        seen_keys.add(dedup_key)
        records.append({
            "title": title[:180],
            "url": href,
            "snippet": block_text[:260],
        })

        if len(records) >= limit:
            break

    return records