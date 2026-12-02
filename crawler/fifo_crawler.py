from collections import deque
from datetime import datetime, timezone
import json
from pathlib import Path
from urllib.parse import urldefrag, urljoin, urlparse
from urllib.robotparser import RobotFileParser
from bs4 import BeautifulSoup

from .assets import default_fetch_bytes, extract_tables, save_asset
from .url_utils import DOC_EXTS, IMAGE_EXTS, SKIP_EXTS, canonicalize_url, classify_path

# Tags that hold menus, headers and footers rather than page content. Stripped before
# text/heading extraction so every page doesn't repeat the same nav boilerplate.
BOILERPLATE_SELECTORS = ("nav", "header", "footer", "aside", "[role='navigation']")


def _load_robots(start_norm: str, fetch_bytes_fn, user_agent: str) -> RobotFileParser | None:
    """Fetch and parse robots.txt for the start URL's host. Returns None if unreachable."""
    robots_url = urljoin(start_norm, "/robots.txt")
    rp = RobotFileParser()
    try:
        status, raw_bytes, _ = fetch_bytes_fn(robots_url)
        if status != 200 or not raw_bytes:
            rp.allow_all = True
            return rp
        rp.parse(raw_bytes.decode("utf-8", errors="replace").splitlines())
    except Exception:
        rp.allow_all = True
    return rp


def run_fifo_crawler(
    start_url: str,
    output_file: str = "extracted_data.json",
    assets_dir: str = "extracted_assets",
    max_depth: int = 2,
    max_pages: int = 30,
    max_assets: int = 50,
    same_domain_only: bool = True,
    fetch_bytes_fn=default_fetch_bytes,
    respect_robots: bool = True,
    user_agent: str = "EthenBot",
) -> dict:
    start_norm = canonicalize_url(start_url, start_url)
    if not start_norm:
        raise ValueError(f"Invalid start_url: {start_url}")

    allowed_host = urlparse(start_norm).netloc.lower()
    out_path = Path(output_file)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    assets_root = Path(assets_dir)

    robots = _load_robots(start_norm, fetch_bytes_fn, user_agent) if respect_robots else None
    robots_blocked: list[str] = []

    fifo_queue: deque[dict] = deque([{
        "url": start_norm,
        "depth": 0,
        "parent_url": None,
        "anchor_text": "START_PAGE",
    }])
    visited_pages: set[str] = {start_norm}
    seen_assets: set[str] = set()

    pages_data: list[dict] = []
    assets_data: list[dict] = []
    failed_data: list[dict] = []

    while fifo_queue and len(pages_data) < max_pages:
        task = fifo_queue.popleft()
        url = task["url"]
        depth = task["depth"]

        if depth > max_depth:
            continue

        if robots is not None and not robots.can_fetch(user_agent, url):
            robots_blocked.append(url)
            continue

        try:
            status, raw_bytes, ctype = fetch_bytes_fn(url)
        except Exception as exc:
            failed_data.append({
                "url": url,
                "depth": depth,
                "parent_url": task["parent_url"],
                "anchor_text": task["anchor_text"],
                "error": str(exc),
            })
            continue

        kind = classify_path(url, ctype)
        if kind in ("document", "image"):
            if len(assets_data) < max_assets:
                asset = save_asset(url, kind, task["parent_url"] or url, assets_root, fetch_bytes_fn)
                if asset:
                    # save_asset returns a dict with "error" on a failed download; that is
                    # not a saved asset, so it belongs in failed_data, not assets_data.
                    if "error" in asset:
                        failed_data.append({
                            "url": url,
                            "depth": depth,
                            "parent_url": task["parent_url"],
                            "anchor_text": task["anchor_text"],
                            "error": asset["error"],
                        })
                    else:
                        assets_data.append(asset)
            continue

        if status != 200 or not raw_bytes:
            failed_data.append({
                "url": url,
                "depth": depth,
                "parent_url": task["parent_url"],
                "anchor_text": task["anchor_text"],
                "status": status,
            })
            continue

        html = raw_bytes.decode("utf-8", errors="replace")
        soup = BeautifulSoup(html, "html.parser")
        for bad in soup(["script", "style", "noscript"]):
            bad.decompose()

        # `scope` keeps nav/header/footer so links inside menus still get discovered and
        # crawled. `content_scope` is a copy with that boilerplate stripped, used only for
        # the text/headings/tables that actually describe the page, so the same menu text
        # doesn't repeat verbatim on every single page in the output.
        scope = soup.select_one("main") or soup.select_one("article") or soup.body or soup
        content_scope = BeautifulSoup(str(scope), "html.parser")
        for boiler in content_scope.select(", ".join(BOILERPLATE_SELECTORS)):
            boiler.decompose()

        title = " ".join((soup.title.string or "").split()) if soup.title and soup.title.string else ""
        headings = [
            " ".join(h.get_text(" ", strip=True).split())
            for h in content_scope.find_all(["h1", "h2", "h3"])
            if h.get_text(strip=True)
        ]
        text = " ".join(content_scope.get_text(" ", strip=True).split())
        tables = extract_tables(content_scope)

        page_images: list[str] = []
        for img in scope.find_all("img", src=True):
            img_url = canonicalize_url(url, img["src"])
            if not img_url:
                continue
            page_images.append(img_url)
            if len(assets_data) < max_assets and img_url not in seen_assets:
                seen_assets.add(img_url)
                alt_text = " ".join((img.get("alt") or "").split())[:200]
                asset = save_asset(
                    img_url,
                    kind="image",
                    parent_url=url,
                    assets_dir=assets_root,
                    fetch_bytes_fn=fetch_bytes_fn,
                    extra={"alt_text": alt_text},
                )
                if asset and "error" not in asset:
                    assets_data.append(asset)
                elif asset:
                    failed_data.append({"url": img_url, "depth": depth, "parent_url": url,
                                         "anchor_text": "IMAGE", "error": asset["error"]})

        page_docs: list[str] = []
        enqueued_count = 0

        for a in scope.find_all("a", href=True):
            raw_href = a["href"].strip()
            if raw_href.startswith(("mailto:", "tel:", "javascript:", "data:", "#")):
                continue

            joined, _ = urldefrag(urljoin(url, raw_href))
            low_path = urlparse(joined).path.lower()
            anchor = " ".join(a.get_text(" ", strip=True).split())[:160]

            if low_path.endswith(DOC_EXTS):
                page_docs.append(joined)
                if len(assets_data) < max_assets and joined not in seen_assets:
                    seen_assets.add(joined)
                    asset = save_asset(
                        joined,
                        kind="document",
                        parent_url=url,
                        assets_dir=assets_root,
                        fetch_bytes_fn=fetch_bytes_fn,
                        extra={"anchor_text": anchor},
                    )
                    if asset and "error" not in asset:
                        assets_data.append(asset)
                    elif asset:
                        failed_data.append({"url": joined, "depth": depth, "parent_url": url,
                                             "anchor_text": anchor, "error": asset["error"]})
                continue

            if low_path.endswith(SKIP_EXTS) or low_path.endswith(IMAGE_EXTS):
                continue

            norm_link = canonicalize_url(url, raw_href)
            if not norm_link:
                continue
            if same_domain_only and urlparse(norm_link).netloc.lower() != allowed_host:
                continue

            if depth < max_depth and norm_link not in visited_pages:
                visited_pages.add(norm_link)
                fifo_queue.append({
                    "url": norm_link,
                    "depth": depth + 1,
                    "parent_url": url,
                    "anchor_text": anchor,
                })
                enqueued_count += 1

        pages_data.append({
            "url": url,
            "title": title[:200],
            "depth": depth,
            "parent_url": task["parent_url"],
            "anchor_text": task["anchor_text"],
            "fetched_at_utc": datetime.now(timezone.utc).isoformat(),
            "headings": headings[:30],
            "tables": tables,
            "text": text,
            "images_found": page_images,
            "documents_found": page_docs,
            "links_enqueued_fifo": enqueued_count,
        })

    result = {
        "start_url": start_norm,
        "crawl_order": "FIFO",
        "completed_at_utc": datetime.now(timezone.utc).isoformat(),
        "pages_extracted_count": len(pages_data),
        "assets_saved_count": len(assets_data),
        "failed_count": len(failed_data),
        "remaining_in_fifo_queue": len(fifo_queue),
        "robots_blocked_count": len(robots_blocked),
        "robots_blocked": robots_blocked,
        "pages": pages_data,
        "assets": assets_data,
        "failed": failed_data,
    }

    out_path.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    return result


if __name__ == "__main__":
    summary = run_fifo_crawler(
        start_url="https://books.toscrape.com/",
        output_file="fifo_crawl_result.json",
        assets_dir="fifo_assets",
        max_depth=2,
        max_pages=15,
        max_assets=25,
        same_domain_only=True,
    )
    print(json.dumps({k: v for k, v in summary.items() if k not in ("pages", "assets")}, indent=2))