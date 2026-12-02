import random
import time
from urllib.parse import urlparse
import requests

PHONE_TAILSCALE_IP = "100.65.52.47"  # Replace with your phone's Tailscale IP
PROXY_PORT = "8080"
ROTATE_WEBHOOK_URL = "https://trigger.macrodroid.com/7c6ab995-ceb9-4fe6-90f0-bb6ab4b15988/RotateMobileIp"

PROXY_ENDPOINT = f"http://{PHONE_TAILSCALE_IP}:{PROXY_PORT}"
PROXIES = {
    "http": PROXY_ENDPOINT,
    "https": PROXY_ENDPOINT,
}

IP_CHECK_URLS = ["https://api.ipify.org", "https://ifconfig.me/ip"]
_LAST_HIT_BY_HOST: dict[str, float] = {}


def pace_request(url: str, min_delay: float = 2.0, max_delay: float = 5.0) -> None:
    """Enforce a randomized pause between requests to the same host to avoid bursts."""
    host = urlparse(url).netloc or "default"
    now = time.monotonic()
    last_hit = _LAST_HIT_BY_HOST.get(host)

    if last_hit is not None:
        target_gap = random.uniform(min_delay, max_delay)
        elapsed = now - last_hit
        if elapsed < target_gap:
            time.sleep(target_gap - elapsed)

    _LAST_HIT_BY_HOST[host] = time.monotonic()


def get_public_ip(retries: int = 12, delay: float = 2.0) -> str | None:
    """Fetch current outbound IP through the mobile proxy."""
    for _ in range(retries):
        for url in IP_CHECK_URLS:
            try:
                resp = requests.get(url, proxies=PROXIES, timeout=6)
                if resp.status_code == 200 and resp.text.strip():
                    return resp.text.strip()
            except requests.RequestException:
                continue
        time.sleep(delay)
    return None


def rotate_mobile_ip(wait_after_trigger: int = 12, max_same_ip_retries: int = 1) -> str | None:
    """Trigger Airplane Mode cycle on the phone and return the new IP."""
    old_ip = get_public_ip(retries=2, delay=1.0)
    print(f"[ROTATE] Current IP: {old_ip or 'Unknown'}")

    new_ip: str | None = None
    for cycle in range(max_same_ip_retries + 1):
        if ROTATE_WEBHOOK_URL:
            try:
                requests.get(ROTATE_WEBHOOK_URL, timeout=10)
                print("[ROTATE] Webhook triggered.")
            except requests.RequestException as exc:
                print(f"[ROTATE] Webhook warning: {exc}")
        else:
            print("[ROTATE] No webhook configured. Toggle Airplane Mode ON then OFF on the phone...")

        # Allow Airplane Mode ON -> wait -> OFF -> cellular & Tailscale reconnect
        time.sleep(wait_after_trigger)
        new_ip = get_public_ip(retries=15, delay=2.0)
        print(f"[ROTATE] Post-rotation IP: {new_ip or 'Unavailable'}")

        if old_ip and new_ip and old_ip == new_ip:
            print("[WARN] Same IP returned (carrier CGNAT pool reuse).")
            if cycle < max_same_ip_retries:
                print("[ROTATE] Retrying rotation to obtain a distinct IP...")
                continue
        break

    return new_ip


def is_layer1_block(resp: requests.Response) -> bool:
    """Detect a response that is a block/rate-limit page, not ordinary content.

    A bare "captcha" or short body isn't enough on its own: lots of normal pages embed
    a login reCAPTCHA widget and still return a full page of real content around it.
    Only a non-2xx status, or a short body that is dominated by block language, counts.
    """
    if resp.status_code in (403, 429, 503):
        return True
    if resp.status_code >= 400:
        return True

    body = resp.text.lower()
    if len(body) > 5000:
        # A real page is long; a block/interstitial page is almost always short.
        return False

    markers = [
        "access denied",
        "too many requests",
        "unusual traffic",
        "verify you are human",
        "attention required! | cloudflare",
        "just a moment...",
        "please enable cookies",
    ]
    return any(m in body for m in markers)


def fetch_url(
    url: str,
    max_rotations: int = 3,
    max_transient_retries: int = 2,
    min_delay: float = 2.0,
    max_delay: float = 5.0,
) -> requests.Response | None:
    """Fetch a URL with per-host pacing, transient error backoff, and capped IP rotation."""
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/131.0.0.0 Safari/537.36"
        )
    }

    rotations_used = 0

    while True:
        transient_attempts = 0

        while True:
            pace_request(url, min_delay=min_delay, max_delay=max_delay)
            try:
                resp = requests.get(url, headers=headers, proxies=PROXIES, timeout=15)
            except requests.RequestException as exc:
                transient_attempts += 1
                if transient_attempts > max_transient_retries:
                    print(f"[ERROR] Transient network retries exhausted for {url}: {exc}")
                    return None
                backoff = (1.5 * transient_attempts) + random.uniform(0.3, 1.2)
                print(f"[GUARD] Transient error ({exc}); backing off {backoff:.1f}s...")
                time.sleep(backoff)
                continue

            if resp.status_code == 429:
                retry_after = resp.headers.get("Retry-After")
                if retry_after and retry_after.isdigit():
                    wait_sec = min(float(retry_after), 30.0)
                    print(f"[GUARD] HTTP 429 with Retry-After={wait_sec}s; waiting...")
                    time.sleep(wait_sec)

            if is_layer1_block(resp):
                print(f"[BLOCK] HTTP {resp.status_code} detected for {url}")
                if rotations_used < max_rotations:
                    rotations_used += 1
                    print(f"[GUARD] Triggering rotation {rotations_used}/{max_rotations}...")
                    rotate_mobile_ip()
                    break  # Re-enter outer loop with fresh mobile IP
                print("[GUARD] Block/rate-limit persists after max rotations.")
                return resp

            return resp


if __name__ == "__main__":
    initial_ip = get_public_ip()
    print(f"[INIT] Mobile proxy IP: {initial_ip}")

    target = "https://httpbin.org/ip"
    result = fetch_url(target)
    if result:
        print(f"[SUCCESS] Fetched {target} (Status {result.status_code}, {len(result.text)} bytes)")
    else:
        print("[FAILED] Could not fetch target after IP rotations.")