import time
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


def rotate_mobile_ip(wait_after_trigger: int = 12) -> str | None:
    """Trigger Airplane Mode cycle on the phone and return the new IP."""
    old_ip = get_public_ip(retries=2, delay=1.0)
    print(f"[ROTATE] Current IP: {old_ip or 'Unknown'}")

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
    return new_ip


def is_layer1_block(resp: requests.Response) -> bool:
    """Detect common IP blocks / rate limits / challenge pages."""
    if resp.status_code in (403, 429, 503):
        return True
    body = resp.text.lower()
    markers = [
        "access denied",
        "too many requests",
        "unusual traffic",
        "captcha",
        "verify you are human",
    ]
    return any(m in body for m in markers)


def fetch_url(url: str, max_rotations: int = 3) -> requests.Response | None:
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/131.0.0.0 Safari/537.36"
        )
    }

    for attempt in range(max_rotations + 1):
        try:
            resp = requests.get(url, headers=headers, proxies=PROXIES, timeout=15)
            if not is_layer1_block(resp):
                return resp
            print(f"[BLOCK] HTTP {resp.status_code} on attempt {attempt + 1} for {url}")
        except requests.RequestException as exc:
            print(f"[ERROR] Request failed on attempt {attempt + 1}: {exc}")

        if attempt < max_rotations:
            rotate_mobile_ip()

    return None


if __name__ == "__main__":
    initial_ip = get_public_ip()
    print(f"[INIT] Mobile proxy IP: {initial_ip}")

    target = "https://httpbin.org/ip"
    result = fetch_url(target)
    if result:
        print(f"[SUCCESS] Fetched {target} (Status {result.status_code}, {len(result.text)} bytes)")
    else:
        print("[FAILED] Could not fetch target after IP rotations.")