from __future__ import annotations

import logging
import time
from typing import Any, Dict, Optional
import requests
from .config import ProxyConfig

BAN_CODES = {403, 407, 429, 503}
CHALLENGE_MARKERS = (
    "just a moment",
    "attention required",
    "cf-chl",
    "captcha",
    "access denied",
    "please verify you are a human",
    "enable javascript and cookies",
)
DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "en-US,en;q=0.9",
}

logger = logging.getLogger("proxy_agent")

class ProxyClient:
    def __init__(
        self,
        config: ProxyConfig,
        max_retries: int = 5,
        timeout: int = 20,
    ):
        self.config = config
        self.max_retries = max_retries
        self.timeout = timeout
        self.session = requests.Session()
        self.session.headers.update(DEFAULT_HEADERS)

    @staticmethod
    def _is_blocked(resp: requests.Response) -> bool:
        if resp.status_code in BAN_CODES:
            return True
        snippet = resp.text[:3000].lower()
        return any(marker in snippet for marker in CHALLENGE_MARKERS)

    def get(
        self,
        url: str,
        session_id: Optional[str] = None,
        **kwargs: Any,
    ) -> requests.Response:
        last_error: Optional[Exception] = None

        for attempt in range(1, self.max_retries + 1):
            # Grab a rotating proxy from your Webshare list for this attempt
            proxies = self.config.get_random_proxy()
            
            try:
                resp = self.session.get(
                    url, proxies=proxies, timeout=self.timeout, **kwargs
                )
                if self._is_blocked(resp):
                    logger.warning(
                        "[%d/%d] Blocked (%s) on %s — rotating proxy IP",
                        attempt, self.max_retries, resp.status_code, url,
                    )
                    time.sleep(2 ** attempt)
                    continue
                return resp
            except requests.RequestException as exc:
                last_error = exc
                logger.warning(
                    "[%d/%d] Error on %s: %s",
                    attempt, self.max_retries, url, exc,
                )
                time.sleep(2 ** attempt)

        raise RuntimeError(
            f"Failed after {self.max_retries} attempts on {url}"
            + (f": {last_error}" if last_error else "")
        )

    def check_ip(self) -> str:
        return self.get("https://httpbin.org/ip").json()["origin"]