"""In-process login failure throttle (per email + client address).

Small on purpose: a dict of recent failure times guarded by a lock. State lives in
this process only, so it resets on restart and is not shared between workers; that
is enough to blunt password guessing against a single local API process.
"""

import threading
import time
from collections import deque
from collections.abc import Callable

MAX_FAILURES = 5
WINDOW_SECONDS = 15 * 60
MAX_TRACKED_KEYS = 10_000


class LoginThrottle:
    """Allow ``max_failures`` failed attempts per key within a sliding window."""

    def __init__(
        self,
        max_failures: int = MAX_FAILURES,
        window_seconds: float = WINDOW_SECONDS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.max_failures = max_failures
        self.window_seconds = window_seconds
        self._clock = clock
        self._failures: dict[tuple[str, str], deque[float]] = {}
        self._lock = threading.Lock()

    def _recent(self, key: tuple[str, str], now: float) -> deque[float]:
        times = self._failures.get(key)
        if times is None:
            return deque()
        while times and now - times[0] >= self.window_seconds:
            times.popleft()
        if not times:
            del self._failures[key]
        return times

    def retry_after(self, email: str, client: str) -> int | None:
        """Seconds until another attempt is allowed, or None when not locked out."""
        key = (email, client)
        with self._lock:
            now = self._clock()
            times = self._recent(key, now)
            if len(times) < self.max_failures:
                return None
            return max(1, int(times[0] + self.window_seconds - now) + 1)

    def record_failure(self, email: str, client: str) -> None:
        key = (email, client)
        with self._lock:
            now = self._clock()
            if key not in self._failures and len(self._failures) >= MAX_TRACKED_KEYS:
                self._evict(now)
                if len(self._failures) >= MAX_TRACKED_KEYS:
                    # Every tracked key is locked out. Dropping one would lift its lock,
                    # so the new key goes untracked instead.
                    return
            times = self._failures.setdefault(key, deque())
            times.append(now)
            while len(times) > self.max_failures:
                times.popleft()

    def reset(self, email: str, client: str) -> None:
        """Forget failures after a successful sign-in."""
        with self._lock:
            self._failures.pop((email, client), None)

    def _evict(self, now: float) -> None:
        """Make room for one key: drop expired keys, then the oldest unlocked keys.

        A key that is currently locked out is never evicted; otherwise an attacker could
        lift a lock by failing logins for enough other emails to push it out.
        """
        for key in list(self._failures):
            self._recent(key, now)
        if len(self._failures) < MAX_TRACKED_KEYS:
            return
        for key in list(self._failures):
            if len(self._failures[key]) < self.max_failures:
                del self._failures[key]
                if len(self._failures) < MAX_TRACKED_KEYS:
                    return
