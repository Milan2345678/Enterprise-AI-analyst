"""Small process-local sliding-window limiter for interactive chat requests."""

from collections import OrderedDict, deque
from math import ceil
from time import monotonic


class SlidingWindowRateLimiter:
    """Bounded per-client request limiter suitable for a single API process."""

    def __init__(
        self,
        limit: int,
        window_seconds: float = 60,
        max_clients: int = 10000,
    ) -> None:
        if limit < 1 or window_seconds <= 0 or max_clients < 1:
            raise ValueError("Rate-limit settings must be positive.")
        self.limit = limit
        self.window_seconds = window_seconds
        self.max_clients = max_clients
        self._requests: OrderedDict[str, deque[float]] = OrderedDict()

    def check(self, client_key: str, now: float | None = None) -> tuple[bool, int]:
        """Return whether a request is allowed and the retry delay in seconds."""
        current = monotonic() if now is None else now
        cutoff = current - self.window_seconds
        requests = self._requests.setdefault(client_key, deque())
        while requests and requests[0] <= cutoff:
            requests.popleft()
        self._requests.move_to_end(client_key)

        if len(requests) >= self.limit:
            return False, max(1, ceil(requests[0] + self.window_seconds - current))

        requests.append(current)
        while len(self._requests) > self.max_clients:
            self._requests.popitem(last=False)
        return True, 0
