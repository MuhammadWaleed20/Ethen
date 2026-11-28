from playwright.sync_api import Locator, Page

VISIBILITY_CHECK_JS = """
(el) => {
  if (!el) return { visible: false, reason: "missing_element" };

  // Walk up ancestors to check display:none and effective visibility
  let curr = el;
  let effectiveVisibility = null;

  while (curr && curr.nodeType === Node.ELEMENT_NODE) {
    const style = window.getComputedStyle(curr);
    if (!style) break;

    if (style.display === "none") {
      return { visible: false, reason: "display_none" };
    }
    if (parseFloat(style.opacity || "1") <= 0) {
      return { visible: false, reason: "zero_opacity" };
    }
    if (effectiveVisibility === null && (style.visibility === "hidden" || style.visibility === "collapse")) {
      effectiveVisibility = style.visibility;
    } else if (curr === el && style.visibility === "visible") {
      effectiveVisibility = "visible";
    }
    curr = curr.parentElement;
  }

  if (effectiveVisibility && effectiveVisibility !== "visible") {
    return { visible: false, reason: `visibility_${effectiveVisibility}` };
  }

  const rect = el.getBoundingClientRect();
  if (rect.width <= 1 || rect.height <= 1) {
    return { visible: false, reason: "zero_or_tiny_bounds" };
  }

  const vw = window.innerWidth || document.documentElement.clientWidth || 0;
  const vh = window.innerHeight || document.documentElement.clientHeight || 0;

  // Reject elements placed far off-screen (common honeypot trick)
  if (rect.right < -50 || rect.bottom < -50 || rect.left > vw + 50 || rect.top > vh + 2000) {
    return { visible: false, reason: "offscreen_coordinates" };
  }

  return { visible: true, reason: "ok" };
}
"""


def is_element_visible_sync(locator: Locator) -> tuple[bool, str]:
    """Evaluate computed styles and bounding box to filter out honeypot elements."""
    try:
        result = locator.evaluate(VISIBILITY_CHECK_JS)
        if isinstance(result, dict):
            return bool(result.get("visible")), str(result.get("reason", "unknown"))
        return False, "invalid_eval_result"
    except Exception as exc:
        return False, f"eval_error:{exc}"


def filter_visible_links_sync(page: Page, selector: str = "a[href]") -> list[dict]:
    """Return visible links with hrefs while skipping hidden or honeypot anchors."""
    items: list[dict] = []
    locators = page.locator(selector).all()

    for loc in locators:
        ok, reason = is_element_visible_sync(loc)
        if not ok:
            continue
        try:
            href = (loc.get_attribute("href") or "").strip()
            text = " ".join((loc.inner_text() or "").split())
        except Exception:
            continue
        if href:
            items.append({"text": text, "href": href, "visibility": reason})

    return items