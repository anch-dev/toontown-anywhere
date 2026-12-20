"""Import for its side effect: makes the steering smoother's random aim drift reproducible, so timing-sensitive tests do not flake."""
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "web" / "game"))
from anywhere_agent import steer  # noqa: E402

_orig = steer.Humanizer.__init__


def _seeded(self, clock=None, rng=None, jitter=True):
    import time
    _orig(self, clock or time.monotonic, rng or random.Random(1234), jitter)


steer.Humanizer.__init__ = _seeded
