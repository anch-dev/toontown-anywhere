"""Detects 'holding forward but not moving' with an injectable clock."""
import math
import time


class StuckDetector:
    def __init__(self, window=1.5, min_move=0.4, clock=time.monotonic):
        self.window, self.min_move, self.clock = window, min_move, clock
        self.reset()

    def reset(self):
        self._anchor = None
        self._t0 = None

    def update(self, pos, trying_to_move):
        now = self.clock()
        if not trying_to_move or self._anchor is None:
            self._anchor, self._t0 = pos, now
            return False
        if math.dist(pos, self._anchor) >= self.min_move:
            self._anchor, self._t0 = pos, now
            return False
        return (now - self._t0) >= self.window
