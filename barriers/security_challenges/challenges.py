import time
from dataclasses import dataclass, field
from typing import Callable

CHALLENGE_MARKERS = (
    "cf-browser-verification",
    "challenge-platform",
    "just a moment...",
    "g-recaptcha",
    "h-captcha",
    "cf-turnstile",
    "attention required! | cloudflare",
    "verify you are human",
)


@dataclass
class SolverCircuitBreaker:
    failure_threshold: int = 3
    cooldown_seconds: float = 60.0
    consecutive_failures: int = 0
    open_until: float = 0.0

    def is_open(self) -> bool:
        if self.open_until <= 0:
            return False
        if time.monotonic() >= self.open_until:
            self.open_until = 0.0
            self.consecutive_failures = 0
            return False
        return True

    def record_success(self) -> None:
        self.consecutive_failures = 0
        self.open_until = 0.0

    def record_failure(self) -> None:
        self.consecutive_failures += 1
        if self.consecutive_failures >= self.failure_threshold:
            self.open_until = time.monotonic() + self.cooldown_seconds


@dataclass
class ChallengeHandler:
    min_confidence: float = 0.75
    breaker: SolverCircuitBreaker = field(default_factory=SolverCircuitBreaker)
    solver_fn: Callable[[str, str], dict] | None = None

    def detect_challenge(self, status_code: int, html_or_text: str) -> tuple[bool, str]:
        lowered = (html_or_text or "").lower()
        for marker in CHALLENGE_MARKERS:
            if marker in lowered:
                return True, f"marker:{marker}"
        if status_code in (429, 503) and ("challenge" in lowered or "captcha" in lowered):
            return True, f"status_{status_code}_challenge"
        return False, "none"

    def resolve_if_challenged(self, url: str, status_code: int, html_or_text: str) -> dict:
        challenged, reason = self.detect_challenge(status_code, html_or_text)
        if not challenged:
            return {"challenged": False, "solved": False, "reason": reason}

        if self.solver_fn is None:
            return {"challenged": True, "solved": False, "reason": f"{reason}:no_solver_configured"}

        if self.breaker.is_open():
            return {"challenged": True, "solved": False, "reason": f"{reason}:circuit_breaker_open"}

        try:
            result = self.solver_fn(url, reason) or {}
            confidence = float(result.get("confidence", 0.0))
            token = result.get("token")
            if token and confidence >= self.min_confidence:
                self.breaker.record_success()
                return {
                    "challenged": True,
                    "solved": True,
                    "reason": reason,
                    "token": token,
                    "confidence": confidence,
                }
            self.breaker.record_failure()
            return {
                "challenged": True,
                "solved": False,
                "reason": f"{reason}:low_confidence_or_empty_token",
            }
        except Exception as exc:
            self.breaker.record_failure()
            return {"challenged": True, "solved": False, "reason": f"{reason}:solver_error:{exc}"}