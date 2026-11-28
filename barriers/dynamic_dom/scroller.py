import random
from playwright.sync_api import Page


def bounded_scroll_loop_sync(
    page: Page,
    unique_count_fn,
    max_scrolls: int = 15,
    target_items: int | None = None,
    stale_passes_limit: int = 2,
    end_marker_text: str | None = None,
    min_pause_s: float = 0.8,
    max_pause_s: float = 1.8,
) -> dict:
    """Scroll a page in bounded steps and stop on target, end marker, or stale passes."""
    stale_passes = 0
    last_count = unique_count_fn()
    scrolls_done = 0
    stop_reason = "max_scrolls_reached"

    if target_items is not None and last_count >= target_items:
        return {"scrolls": 0, "unique_items": last_count, "stop_reason": "target_reached"}

    for step in range(1, max_scrolls + 1):
        scrolls_done = step
        step_px = random.randint(500, 950)
        page.evaluate("(px) => window.scrollBy(0, px)", step_px)
        pause_ms = int(random.uniform(min_pause_s, max_pause_s) * 1000)
        page.wait_for_timeout(pause_ms)

        if end_marker_text:
            body_text = page.evaluate("() => (document.body && document.body.innerText) || ''")
            if end_marker_text.lower() in body_text.lower():
                stop_reason = "end_marker_reached"
                last_count = unique_count_fn()
                break

        current_count = unique_count_fn()
        if current_count > last_count:
            last_count = current_count
            stale_passes = 0
        else:
            stale_passes += 1

        if target_items is not None and last_count >= target_items:
            stop_reason = "target_reached"
            break

        if stale_passes >= stale_passes_limit:
            stop_reason = "no_new_items"
            break

    return {
        "scrolls": scrolls_done,
        "unique_items": last_count,
        "stop_reason": stop_reason,
    }