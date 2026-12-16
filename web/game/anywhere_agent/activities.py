"""Small timing helpers for the slower activities (loading screens, minigames, asking an HQ officer for tasks)."""
import time


class Waiter:
    """Measures how long the bot has been waiting on something it cannot influence."""
    def __init__(self, limit, clock=time.monotonic):
        self.limit, self.clock, self._t0 = limit, clock, None

    def tick(self):
        if self._t0 is None:
            self._t0 = self.clock()
        return self.clock() - self._t0

    def expired(self):
        return self._t0 is not None and self.clock() - self._t0 >= self.limit

    def reset(self):
        self._t0 = None


class PickupLimiter:
    """Stops the bot from asking for new tasks forever when none are being offered."""
    def __init__(self, clock=time.monotonic, cooldown=90.0, max_empty=3):
        self.clock, self.cooldown, self.max_empty = clock, cooldown, max_empty
        self._last_at = None
        self._last_count = None
        self._empty = 0

    def can_try(self, count):
        if self._last_count is not None and count != self._last_count:
            self._empty = 0                      # the task list changed since the last visit: new tasks arrived or were finished
        if self._empty >= self.max_empty:
            return False
        return self._last_at is None or self.clock() - self._last_at >= self.cooldown

    def started(self, count):
        if self._last_count is not None and count == self._last_count:
            self._empty += 1
        self._last_at, self._last_count = self.clock(), count
