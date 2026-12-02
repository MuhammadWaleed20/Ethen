import threading
import time
from dataclasses import dataclass, field
from typing import Callable


@dataclass
class SessionRecord:
    session_id: str
    cookies: dict[str, str] = field(default_factory=dict)
    headers: dict[str, str] = field(default_factory=dict)
    proxy_url: str | None = None
    profile_id: str | None = None
    expires_at: float | None = None
    refresh_count: int = 0

    def is_expired(self, skew_seconds: float = 10.0) -> bool:
        if self.expires_at is None:
            return False
        return time.monotonic() >= (self.expires_at - skew_seconds)


class SessionPersistenceManager:
    """Manages session state and serializes refresh/re-auth when workers hit 401/403 walls."""

    def __init__(self, max_refreshes_per_session: int = 3) -> None:
        self._lock = threading.Lock()
        self._sessions: dict[str, SessionRecord] = {}
        self._refreshing: set[str] = set()
        self._refresh_cond = threading.Condition(self._lock)
        self.max_refreshes_per_session = max_refreshes_per_session

    def put_session(self, record: SessionRecord) -> None:
        with self._lock:
            self._sessions[record.session_id] = record

    def get_session(self, session_id: str) -> SessionRecord | None:
        with self._lock:
            return self._sessions.get(session_id)

    def is_expiration_status(self, status_code: int) -> bool:
        return status_code in (401, 403)

    def refresh_session_serialized(
        self,
        session_id: str,
        refresh_callback: Callable[[SessionRecord], SessionRecord],
        force: bool = False,
    ) -> SessionRecord:
        """Ensure only one worker refreshes a given session_id while peers wait.

        force=True skips the is_expired() check and always refreshes. Pass this when
        a caller just saw a 401/403 for this session: a session with no expires_at set
        is never "expired" by the clock, so without force it would refresh exactly once
        and then be treated as good forever, even after the server starts rejecting it.
        """
        with self._refresh_cond:
            while session_id in self._refreshing:
                self._refresh_cond.wait(timeout=30.0)

            current = self._sessions.get(session_id)
            if current is None:
                raise KeyError(f"Unknown session_id: {session_id}")

            if not force and not current.is_expired() and current.refresh_count > 0:
                return current

            if current.refresh_count >= self.max_refreshes_per_session:
                raise RuntimeError(
                    f"Max refreshes ({self.max_refreshes_per_session}) reached for {session_id}"
                )

            self._refreshing.add(session_id)

        try:
            updated = refresh_callback(current)
            updated.refresh_count = current.refresh_count + 1
            with self._refresh_cond:
                self._sessions[session_id] = updated
                self._refreshing.discard(session_id)
                self._refresh_cond.notify_all()
            return updated
        except Exception:
            with self._refresh_cond:
                self._refreshing.discard(session_id)
                self._refresh_cond.notify_all()
            raise