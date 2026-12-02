from datetime import datetime, timezone
import hashlib
from pathlib import Path
from urllib.parse import urlparse
import requests

DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "en-US,en;q=0.9",
}


def default_fetch_bytes(url: str, timeout: float = 20.0) -> tuple[int, bytes, str]:
    resp = requests.get(url, headers=DEFAULT_HEADERS, timeout=timeout)
    ctype = resp.headers.get("Content-Type", "")
    return resp.status_code, resp.content, ctype


def extract_tables(scope) -> list[list[list[str]]]:
    tables_out: list[list[list[str]]] = []
    for tbl in scope.find_all("table"):
        rows: list[list[str]] = []
        for tr in tbl.find_all("tr"):
            cells = [" ".join(c.get_text(" ", strip=True).split()) for c in tr.find_all(["th", "td"])]
            if any(cells):
                rows.append(cells)
        if rows:
            tables_out.append(rows)
    return tables_out


def save_asset(
    url: str,
    kind: str,
    parent_url: str,
    assets_dir: Path,
    fetch_bytes_fn=default_fetch_bytes,
    extra: dict | None = None,
) -> dict | None:
    try:
        status, content, ctype = fetch_bytes_fn(url)
        if status != 200 or not content:
            return {
                "kind": kind,
                "url": url,
                "parent_url": parent_url,
                "error": f"HTTP {status}" if status != 200 else "empty response body",
                "fetched_at_utc": datetime.now(timezone.utc).isoformat(),
            }

        sha_full = hashlib.sha256(content).hexdigest()
        ext = Path(urlparse(url).path).suffix.lower()
        if not ext or len(ext) > 6:
            if "pdf" in ctype.lower():
                ext = ".pdf"
            elif "image/" in ctype.lower():
                # e.g. "image/svg+xml" -> "svg", "image/jpeg" -> "jpeg", not the raw subtype
                subtype = ctype.lower().split("image/")[1].split(";")[0].strip()
                ext = "." + subtype.split("+")[0]
            else:
                ext = ".bin"

        folder = assets_dir / ("pdfs_docs" if kind == "document" else "images")
        folder.mkdir(parents=True, exist_ok=True)
        file_path = folder / f"{sha_full[:14]}{ext}"
        file_path.write_bytes(content)

        return {
            "kind": kind,
            "url": url,
            "parent_url": parent_url,
            "saved_path": str(file_path),
            "size_bytes": len(content),
            "content_type": ctype,
            "sha256": sha_full,
            "fetched_at_utc": datetime.now(timezone.utc).isoformat(),
            **(extra or {}),
        }
    except Exception as exc:
        return {
            "kind": kind,
            "url": url,
            "parent_url": parent_url,
            "error": str(exc),
            "fetched_at_utc": datetime.now(timezone.utc).isoformat(),
        }