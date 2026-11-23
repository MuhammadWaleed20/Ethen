import importlib
from pathlib import Path

try:
    from curl_cffi import requests as curl_requests
    HAS_CURL_CFFI = True
except ImportError:
    curl_requests = None
    HAS_CURL_CFFI = False

import requests


def _load_first_module(candidates: list[str]):
    """Load the first importable module from a list of candidate paths."""
    for mod_name in candidates:
        try:
            return importlib.import_module(mod_name)
        except ModuleNotFoundError:
            continue
    return None


# 1. Load Layer 1 (IP blacklisting / mobile proxy / rotation)
L1_MOD = _load_first_module([
    "barriers.ip_blacklisting.mobile_scrapper",
    "barriers.ip_blacklisting.mobile_scraper",
])

# 2. Load Layer 2 (TLS / JA3-JA4 / HTTP2-3 fingerprinting)
L2_MOD = _load_first_module([
    "barriers.tls_fingerprinting.tls_client",
    "barriers.tls_fingerprinting.client",
])


def get_layer1_proxies() -> dict[str, str]:
    """Pull proxy config from Layer 1 module if available, else fallback."""
    if L1_MOD and hasattr(L1_MOD, "PROXIES"):
        return getattr(L1_MOD, "PROXIES")
    return {
        "http": "http://100.65.52.47:8080",
        "https": "http://100.65.52.47:8080",
    }


def get_current_ip() -> str | None:
    """Get current outbound IP via Layer 1 helper if available, or Layer 2 + proxy."""
    if L1_MOD and hasattr(L1_MOD, "get_public_ip"):
        return L1_MOD.get_public_ip()
    if L1_MOD and hasattr(L1_MOD, "get_mobile_ip"):
        return L1_MOD.get_mobile_ip()

    proxies = get_layer1_proxies()
    for url in ("https://api.ipify.org", "https://ifconfig.me/ip"):
        try:
            if HAS_CURL_CFFI and curl_requests is not None:
                r = curl_requests.get(url, proxies=proxies, impersonate="chrome131", timeout=6)
            else:
                r = requests.get(url, proxies=proxies, timeout=6)
            if r.status_code == 200 and r.text.strip():
                return r.text.strip()
        except Exception:
            continue
    return None


def trigger_rotation() -> str | None:
    """Trigger Layer 1 IP rotation if available."""
    if L1_MOD and hasattr(L1_MOD, "rotate_mobile_ip"):
        return L1_MOD.rotate_mobile_ip()
    if L1_MOD and hasattr(L1_MOD, "rotate_ip"):
        return L1_MOD.rotate_ip()
    return None


def fetch_target(url: str, impersonate: str = "chrome131", timeout: float = 15.0):
    """Fetch using Layer 2 (curl_cffi) + Layer 1 mobile proxy, with pacing if available."""
    proxies = get_layer1_proxies()

    if L1_MOD and hasattr(L1_MOD, "pace_request"):
        L1_MOD.pace_request(url)

    # Prefer Layer 2 module's fetch function if present
    if L2_MOD and hasattr(L2_MOD, "fetch_layer2"):
        return L2_MOD.fetch_layer2(url, impersonate=impersonate, proxies=proxies, timeout=timeout)

    if HAS_CURL_CFFI and curl_requests is not None:
        return curl_requests.get(
            url,
            headers={"Accept-Language": "en-US,en;q=0.9"},
            proxies=proxies,
            impersonate=impersonate,
            timeout=timeout,
        )

    return requests.get(url, proxies=proxies, timeout=timeout)


def check_is_blocked(resp) -> bool:
    """Delegate block detection to Layer 1 module if available."""
    if resp is None:
        return True
    if L1_MOD and hasattr(L1_MOD, "is_layer1_block"):
        return L1_MOD.is_layer1_block(resp)
    if L1_MOD and hasattr(L1_MOD, "is_blocked"):
        return L1_MOD.is_blocked(resp)
    return resp.status_code in (403, 429, 503)


def run_pipeline(target_url: str = "https://httpbin.org/ip", max_rotations: int = 2):
    print(f"[MAIN] L1 loaded: {bool(L1_MOD)} | L2 loaded: {bool(L2_MOD)} | curl_cffi: {HAS_CURL_CFFI}")
    ip = get_current_ip()
    print(f"[MAIN] Current Mobile IP: {ip}")

    rotations = 0
    while True:
        resp = fetch_target(target_url)
        if resp is None:
            print("[MAIN] Request returned None.")
            return None

        if not check_is_blocked(resp):
            print(f"[MAIN] Success -> {target_url} (Status {resp.status_code}, {len(resp.text)} bytes)")
            return resp

        print(f"[MAIN] Block/rate-limit detected (Status {resp.status_code})")
        if rotations < max_rotations:
            rotations += 1
            print(f"[MAIN] Rotating mobile IP ({rotations}/{max_rotations})...")
            trigger_rotation()
        else:
            print("[MAIN] Max rotations reached.")
            return resp


if __name__ == "__main__":
    project_root = Path(__file__).resolve().parent
    print(f"[MAIN] Project root: {project_root}")
    run_pipeline("https://httpbin.org/ip")