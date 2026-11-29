from urllib.parse import urldefrag, urljoin, urlparse

IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".webp", ".gif")
DOC_EXTS = (".pdf", ".doc", ".docx", ".xls", ".xlsx", ".csv", ".ppt", ".pptx")
SKIP_EXTS = (
    ".css", ".js", ".woff", ".woff2", ".ttf", ".eot",
    ".svg", ".ico", ".mp4", ".mp3", ".avi", ".zip", ".rar", ".7z",
)


def canonicalize_url(base_url: str, href: str) -> str | None:
    if not href:
        return None
    raw = href.strip()
    if raw.startswith(("mailto:", "tel:", "javascript:", "data:", "#")):
        return None

    joined = urljoin(base_url, raw)
    no_frag, _ = urldefrag(joined)
    parsed = urlparse(no_frag)

    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return None

    path = parsed.path or "/"
    if path != "/" and path.endswith("/"):
        path = path.rstrip("/")

    return parsed._replace(path=path).geturl()


def classify_path(url: str, content_type: str = "") -> str:
    low_url = url.lower()
    low_ct = (content_type or "").lower()

    if low_url.endswith(DOC_EXTS) or "application/pdf" in low_ct:
        return "document"
    if low_url.endswith(IMAGE_EXTS) or low_ct.startswith("image/"):
        return "image"
    if low_url.endswith(SKIP_EXTS):
        return "skip"
    return "page"