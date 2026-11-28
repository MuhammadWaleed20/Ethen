from playwright.sync_api import Page, TimeoutError as PlaywrightTimeoutError


def wait_for_hydration_sync(
    page: Page,
    selector: str | None = None,
    min_text_len: int = 50,
    timeout_ms: int = 15000,
    settle_ms: int = 800,
) -> bool:
    """Wait until dynamic DOM content hydrates (optional selector + non-empty body text)."""
    try:
        page.wait_for_load_state("domcontentloaded", timeout=timeout_ms)
    except PlaywrightTimeoutError:
        pass

    if selector:
        try:
            page.wait_for_selector(selector, state="attached", timeout=timeout_ms)
        except PlaywrightTimeoutError:
            return False

    try:
        page.wait_for_function(
            """(minLen) => {
                const txt = (document.body && document.body.innerText) ? document.body.innerText.trim() : "";
                return txt.length >= minLen;
            }""",
            arg=min_text_len,
            timeout=timeout_ms,
        )
    except PlaywrightTimeoutError:
        return False

    if settle_ms > 0:
        page.wait_for_timeout(settle_ms)
    return True