"""
Ethen - a single entry point that wires every barrier layer and the crawler together,
then scrapes one target site end to end as a self-test.

Run from the repo root:
    python main.py                                  # scrape FUUAST Islamabad, no proxy
    python main.py https://some-other-site.edu.pk   # different target
    ETHEN_USE_PROXY=1 python main.py                # route via your phone proxy (Layer 1)
    ETHEN_VERIFY_SSL=0 python main.py               # if the site has a broken SSL cert
    ETHEN_MAX_PAGES=1000 ETHEN_MAX_DEPTH=8 python main.py   # crawl deeper / more pages
    ETHEN_ALL_DOMAINS=1 python main.py              # also follow links to other websites
    ETHEN_IGNORE_ROBOTS=1 python main.py            # ignore robots.txt (off by default - don't)

Layers exercised:
    L1  ip_blacklisting         proxy + per-host pacing (proxy only when ETHEN_USE_PROXY=1)
    L2  tls_fingerprinting      curl_cffi Chrome TLS/HTTP2 impersonation (static fetch + crawler)
    L3  browser_fingerprinting  Playwright init script / device profile
    L4  behaviour_heuristics    human-like scrolling and pacing
    L5  dynamic_dom             hydration wait, bounded scroll loop, card extraction
    L6  security_challenges     challenge detection, visible-link filter, session persistence
    +   crawler                 FIFO crawler on top of L2 + L1 pacing, honoring robots.txt

Output goes to scrape_output/<host>/:
    result.json          - the full PASS/FAIL report plus crawl summary
    crawl.json           - raw crawler output (pages, assets, failed, robots_blocked)
    all_pages_text.txt    - readable per-page text + tables, boilerplate (nav/header/footer) stripped
    all_pdfs_text.txt     - readable text extracted from every saved PDF (needs `pip install pypdf`)
    chunks.jsonl          - page + PDF text split into ~1000-char chunks with source metadata,
                            one JSON object per line - the format an agent/RAG pipeline should
                            actually ingest, rather than the two big .txt files above
    assets/               - the downloaded PDFs/docs/images
    home.png              - screenshot from the Playwright run
"""
import json
import os
import re
import sys
import time
from pathlib import Path
from urllib.parse import urlparse

DEFAULT_TARGET = "https://www.fuuastisb.edu.pk"
TARGET = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_TARGET
HOST = urlparse(TARGET).netloc

USE_PROXY = os.getenv("ETHEN_USE_PROXY", "0") == "1"
VERIFY_SSL = os.getenv("ETHEN_VERIFY_SSL", "1") != "0"
MAX_PAGES = int(os.getenv("ETHEN_MAX_PAGES", "300"))
MAX_DEPTH = int(os.getenv("ETHEN_MAX_DEPTH", "5"))
MAX_ASSETS = int(os.getenv("ETHEN_MAX_ASSETS", "300"))
SAME_DOMAIN = os.getenv("ETHEN_ALL_DOMAINS", "0") != "1"
RESPECT_ROBOTS = os.getenv("ETHEN_IGNORE_ROBOTS", "0") != "1"
ASSET_TIMEOUT = float(os.getenv("ETHEN_ASSET_TIMEOUT", "90"))  # big PDFs on slow servers need more than 25s

OUT_DIR = Path("scrape_output") / (HOST or "site")
OUT_DIR.mkdir(parents=True, exist_ok=True)

from barriers.ip_blacklisting import mobile_scrapper as L1
from barriers.tls_fingerprinting.tls_client import create_layer2_session
from barriers.browser_fingerprinting import BrowserDeviceProfile, apply_layer3_sync
from barriers.behaviour_heuristics import dwell_for_content, human_scroll_steps_sync, sleep_gaussian
from barriers.dynamic_dom import bounded_scroll_loop_sync, extract_semantic_cards, wait_for_hydration_sync
from barriers.security_challenges import (
    ChallengeHandler,
    SessionPersistenceManager,
    SessionRecord,
    filter_visible_links_sync,
)
from crawler import run_fifo_crawler

PROXIES = L1.PROXIES if USE_PROXY else None
REPORT: list[tuple[str, str, str]] = []  # (layer, PASS/FAIL/SKIP, detail)


def check(layer: str, ok: bool | None, detail: str) -> None:
    status = "SKIP" if ok is None else ("PASS" if ok else "FAIL")
    REPORT.append((layer, status, detail))
    print(f"[{status}] {layer}: {detail}")


# --------------------------------------------------------------------------- L1
def run_layer1() -> None:
    if not USE_PROXY:
        check("L1 proxy/IP", None, "proxy disabled (set ETHEN_USE_PROXY=1 to test your phone proxy)")
        return
    ip = L1.get_public_ip(retries=2, delay=1.0)
    check("L1 proxy/IP", bool(ip), f"outbound mobile IP = {ip}")


# --------------------------------------------------------------------------- L2 + L6 (detection)
def run_layer2_and_challenge_check() -> str:
    """Fetch the home page with TLS impersonation, then check it for challenge pages."""
    L1.pace_request(TARGET, min_delay=1.0, max_delay=2.0)
    html = ""
    try:
        with create_layer2_session() as session:
            resp = session.get(TARGET, proxies=PROXIES, timeout=25, verify=VERIFY_SSL)
        html = resp.text or ""
        check(
            "L2 TLS fetch",
            resp.status_code == 200 and len(html) > 500,
            f"HTTP {resp.status_code}, {len(html)} bytes, http_version={getattr(resp, 'http_version', '?')}",
        )
        handler = ChallengeHandler()  # detection only, no solver attached
        challenged, reason = handler.detect_challenge(resp.status_code, html)
        check("L6 challenge detect", not challenged, f"challenged={challenged} ({reason})")
        check("L1 block detect", not L1.is_layer1_block(resp), "no block/rate-limit markers on home page")
    except Exception as exc:
        check("L2 TLS fetch", False, f"{type(exc).__name__}: {exc}")
        if "SSL" in str(exc) or "certificate" in str(exc).lower():
            print("      hint: site certificate problem -> retry with ETHEN_VERIFY_SSL=0")
    return html


# --------------------------------------------------------------------------- crawler on L2 (+ L1 pacing)
def run_crawler() -> dict | None:
    session = create_layer2_session()

    def fetch_bytes_l2(url: str, timeout: float = ASSET_TIMEOUT) -> tuple[int, bytes, str]:
        L1.pace_request(url, min_delay=1.0, max_delay=2.5)  # polite per-host gap, same as a real browser
        r = session.get(url, proxies=PROXIES, timeout=timeout, verify=VERIFY_SSL)
        return r.status_code, r.content, r.headers.get("Content-Type", "")

    try:
        result = run_fifo_crawler(
            start_url=TARGET,
            output_file=str(OUT_DIR / "crawl.json"),
            assets_dir=str(OUT_DIR / "assets"),
            max_depth=MAX_DEPTH,
            max_pages=MAX_PAGES,
            max_assets=MAX_ASSETS,
            same_domain_only=SAME_DOMAIN,
            fetch_bytes_fn=fetch_bytes_l2,
            respect_robots=RESPECT_ROBOTS,
            user_agent="EthenBot",
        )
    except Exception as exc:
        check("Crawler (FIFO)", False, f"{type(exc).__name__}: {exc}")
        return None
    finally:
        session.close()

    pages = result["pages"]
    total_text = sum(len(p["text"]) for p in pages)
    check(
        "Crawler (FIFO)",
        len(pages) > 0,
        f"{len(pages)} pages, {total_text} chars of text, {len(result['assets'])} assets saved, "
        f"{result['failed_count']} failed, {result['remaining_in_fifo_queue']} still queued",
    )
    depths = sorted({p["depth"] for p in pages})
    check("Crawler depth/FIFO", len(depths) > 1 or len(pages) == 1, f"depths reached: {depths}")
    check(
        "robots.txt",
        None if not RESPECT_ROBOTS else True,
        f"{result.get('robots_blocked_count', 0)} URL(s) disallowed and skipped"
        if RESPECT_ROBOTS else "disabled via ETHEN_IGNORE_ROBOTS=1 - not recommended",
    )
    print("\n  First pages crawled:")
    for p in pages[:8]:
        print(f"   d{p['depth']}  {p['title'][:60]!r:64} {p['url']}")
    print()
    export_text_and_chunks(result)
    return result


# --------------------------------------------------------------------------- text export + chunking
def chunk_text(text: str, chunk_chars: int = 1000, overlap_chars: int = 150) -> list[str]:
    """Split on sentence/paragraph boundaries where possible, into overlapping chunks.

    Overlap keeps a sentence that straddles a chunk boundary readable in both chunks,
    which matters when a downstream agent only gets one chunk back from a search.
    """
    text = text.strip()
    if len(text) <= chunk_chars:
        return [text] if text else []

    sentences = re.split(r"(?<=[.!?۔])\s+", text)  # ۔ = Urdu full stop, for bilingual .edu.pk sites
    chunks: list[str] = []
    current = ""
    for sent in sentences:
        if current and len(current) + len(sent) + 1 > chunk_chars:
            chunks.append(current.strip())
            current = current[-overlap_chars:] + " " + sent
        else:
            current = f"{current} {sent}".strip()
    if current.strip():
        chunks.append(current.strip())
    return chunks


def export_text_and_chunks(result: dict) -> None:
    """Write per-page/per-PDF text files for humans, and chunks.jsonl for an agent to ingest."""
    chunks_path = OUT_DIR / "chunks.jsonl"
    chunk_count = 0

    with open(OUT_DIR / "all_pages_text.txt", "w", encoding="utf-8") as f_txt, \
         open(chunks_path, "w", encoding="utf-8") as f_chunks:
        for p in result["pages"]:
            f_txt.write(f"\n{'=' * 100}\nURL: {p['url']}\nTITLE: {p['title']}\n{'=' * 100}\n")
            for t in p["tables"]:
                f_txt.write("[TABLE]\n" + "\n".join(" | ".join(r) for r in t) + "\n[/TABLE]\n")
            f_txt.write(p["text"] + "\n")

            for i, chunk in enumerate(chunk_text(p["text"])):
                f_chunks.write(json.dumps({
                    "source_type": "page",
                    "url": p["url"],
                    "title": p["title"],
                    "chunk_index": i,
                    "text": chunk,
                }, ensure_ascii=False) + "\n")
                chunk_count += 1
            # tables are structured, not prose - keep each one as its own chunk rather than
            # flattening it into the sentence splitter above, which would garble the columns
            for t in p["tables"]:
                f_chunks.write(json.dumps({
                    "source_type": "table",
                    "url": p["url"],
                    "title": p["title"],
                    "chunk_index": 0,
                    "text": "\n".join(" | ".join(r) for r in t),
                }, ensure_ascii=False) + "\n")
                chunk_count += 1

    check("Text export", True, f"{len(result['pages'])} pages -> {OUT_DIR / 'all_pages_text.txt'}")

    pdfs = [a for a in result["assets"] if a["saved_path"].lower().endswith(".pdf")]
    pdf_done = 0
    if pdfs:
        try:
            from pypdf import PdfReader
        except ImportError:
            check("PDF text", None, f"{len(pdfs)} PDFs saved; run `pip install pypdf` to also extract their text")
        else:
            with open(OUT_DIR / "all_pdfs_text.txt", "w", encoding="utf-8") as f_txt, \
                 open(chunks_path, "a", encoding="utf-8") as f_chunks:
                for a in pdfs:
                    try:
                        text = "\n".join((pg.extract_text() or "") for pg in PdfReader(a["saved_path"]).pages)
                    except Exception as exc:
                        text = f"[could not read PDF: {exc}]"
                    else:
                        if text.strip():
                            pdf_done += 1
                            for i, chunk in enumerate(chunk_text(text)):
                                f_chunks.write(json.dumps({
                                    "source_type": "pdf",
                                    "url": a["url"],
                                    "title": Path(a["saved_path"]).name,
                                    "found_on": a["parent_url"],
                                    "chunk_index": i,
                                    "text": chunk,
                                }, ensure_ascii=False) + "\n")
                                chunk_count += 1
                    f_txt.write(f"\n{'=' * 100}\nPDF: {a['url']}\nFOUND ON: {a['parent_url']}\n{'=' * 100}\n{text}\n")
            check("PDF text", pdf_done > 0, f"text extracted from {pdf_done}/{len(pdfs)} PDFs "
                                             f"(rest are likely scanned images and need OCR) -> "
                                             f"{OUT_DIR / 'all_pdfs_text.txt'}")

    check("Chunk export", chunk_count > 0, f"{chunk_count} chunks -> {chunks_path}")


# --------------------------------------------------------------------------- L3-L6 in a real browser
def run_browser_layers() -> dict | None:
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        check("L3-L5 browser", None, "Playwright not installed: pip install playwright && playwright install chromium")
        return None

    profile = BrowserDeviceProfile()
    sessions = SessionPersistenceManager()
    data: dict = {}

    try:
        with sync_playwright() as p:
            launch_kwargs = {"headless": True}
            if USE_PROXY:
                launch_kwargs["proxy"] = {"server": L1.PROXY_ENDPOINT}
            browser = p.chromium.launch(**launch_kwargs)
            context = browser.new_context(
                user_agent=profile.user_agent,
                locale=profile.languages[0],
                viewport={"width": profile.viewport_width, "height": profile.viewport_height},
                ignore_https_errors=not VERIFY_SSL,
            )
            page = context.new_page()

            # L3: fingerprint init script, applied before any page script runs
            apply_layer3_sync(page, profile)

            page.goto(TARGET, wait_until="domcontentloaded", timeout=60000)
            snap = page.evaluate(
                "() => ({webdriver: navigator.webdriver, platform: navigator.platform,"
                " languages: Array.from(navigator.languages)})"
            )
            check(
                "L3 fingerprint",
                snap["webdriver"] is False and snap["platform"] == profile.platform,
                f"navigator snapshot: {snap}",
            )

            # L5: wait for the page to hydrate
            hydrated = wait_for_hydration_sync(page, min_text_len=100, timeout_ms=20000)
            check("L5 hydration", hydrated, "body text reached minimum length" if hydrated else "page never hydrated")

            # L4: human-like dwell + scrolling
            text_len = page.evaluate("() => document.body.innerText.length")
            dwell = sleep_gaussian(mean_s=dwell_for_content(text_len), std_s=0.2, min_s=0.5, max_s=4.0)
            human_scroll_steps_sync(page, total_steps=3)
            check("L4 behaviour", True, f"dwelled {dwell:.1f}s, scrolled 3 human-like steps")

            # L5: bounded scroll loop, counting unique links as "items"
            count_links = lambda: page.evaluate(
                "() => new Set(Array.from(document.querySelectorAll('a[href]')).map(a => a.href)).size"
            )
            before = count_links()
            scroll = bounded_scroll_loop_sync(page, unique_count_fn=count_links, max_scrolls=8)
            check(
                "L5 scroll loop",
                True,
                f"{scroll['scrolls']} scrolls, links {before} -> {scroll['unique_items']}, stop={scroll['stop_reason']}",
            )

            # L5: semantic extraction from the rendered DOM
            html = page.content()
            cards = extract_semantic_cards(html, base_url=page.url, limit=40)
            check("L5 card extraction", len(cards) > 0, f"{len(cards)} records (title/url/snippet)")

            # L6: only links a real user could see (drops honeypots / hidden anchors)
            visible = filter_visible_links_sync(page)
            total_links = page.locator("a[href]").count()
            check(
                "L6 visible links",
                len(visible) > 0,
                f"{len(visible)} visible of {total_links} total links "
                f"({total_links - len(visible)} hidden/honeypot/off-screen filtered)",
            )

            # L6: session persistence - store the browser cookies, then force a serialized refresh
            # (force=True: a session with no expiry is never "expired" by the clock, so without
            # force this would only ever refresh once per process, even after a 401/403)
            cookies = {c["name"]: c["value"] for c in context.cookies()}
            sessions.put_session(
                SessionRecord(
                    session_id=HOST,
                    cookies=cookies,
                    headers={"User-Agent": profile.user_agent},
                    proxy_url=L1.PROXY_ENDPOINT if USE_PROXY else None,
                    profile_id="default",
                )
            )
            refreshed = sessions.refresh_session_serialized(HOST, lambda rec: rec, force=True)
            check(
                "L6 session manager",
                refreshed.refresh_count == 1,
                f"{len(cookies)} cookies stored, refresh_count={refreshed.refresh_count}",
            )

            page.screenshot(path=str(OUT_DIR / "home.png"), full_page=False)
            data = {"title": page.title(), "url": page.url, "cards": cards, "visible_links": visible[:100]}
            browser.close()
    except Exception as exc:
        check("L3-L6 browser", False, f"{type(exc).__name__}: {exc}")
        return None
    return data


# --------------------------------------------------------------------------- main
def main() -> None:
    print(f"\n=== Ethen scraper -> {TARGET} (proxy={'ON' if USE_PROXY else 'OFF'}, "
          f"robots.txt={'respected' if RESPECT_ROBOTS else 'IGNORED'}) ===\n")
    t0 = time.time()

    run_layer1()
    run_layer2_and_challenge_check()
    crawl = run_crawler()
    browser = run_browser_layers()

    (OUT_DIR / "result.json").write_text(
        json.dumps(
            {
                "target": TARGET,
                "host": HOST,
                "report": [{"layer": l, "status": s, "detail": d} for l, s, d in REPORT],
                "crawl_summary": {k: v for k, v in (crawl or {}).items()
                                  if k not in ("pages", "assets", "failed", "robots_blocked")},
                "pages": (crawl or {}).get("pages", []),
                "browser": browser,
            },
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    passed = sum(1 for _, s, _ in REPORT if s == "PASS")
    failed = sum(1 for _, s, _ in REPORT if s == "FAIL")
    skipped = sum(1 for _, s, _ in REPORT if s == "SKIP")
    print(f"\n=== {passed} passed, {failed} failed, {skipped} skipped in {time.time() - t0:.0f}s ===")
    print(f"Out dir:   {OUT_DIR}/")
    print(f"Agent data: {OUT_DIR / 'chunks.jsonl'}   Full report: {OUT_DIR / 'result.json'}")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
