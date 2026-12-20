"""Turns the navigator's per-tick 'turn left/right' into movement that looks like a person steering.

A bot that holds a turn key until the heading error is zero, re-decided ten times a second, overshoots and corrects, so the toon
weaves. A person taps the turn key for about as long as the turn needs, lets the toon coast on, and only then looks again. This does
the same: a turn pulse proportional to the angle, a short coast afterwards, no immediate reversal of a turn (unless it is a big
correction), forward kept while the angle is small (arcs, not stop-and-spin), and a slowly drifting aim offset of a couple of degrees
so paths are never ruler-straight. All timing is injectable for tests."""
import random
import time

DEADBAND = 7.0          # degrees of error ignored
TURN_RATE = 95.0        # degrees per second the toon turns while a turn key is held
MIN_PULSE, MAX_PULSE = 0.10, 0.55
COAST = 0.12            # seconds to let the turn take effect before looking again
FLIP_HOLD = 0.35        # seconds before an opposite turn is allowed (unless the error is large)
FORWARD_WHILE_TURNING = 38.0
FORWARD_WHEN_COASTING = 55.0


class Humanizer:
    def __init__(self, clock=time.monotonic, rng=None, jitter=True):
        self.clock = clock
        self.rng = rng or random.Random()
        self.jitter = jitter
        self.reset()

    def reset(self):
        self._pulse_dir = 0
        self._pulse_until = 0.0
        self._coast_until = 0.0
        self._last_dir = 0
        self._last_end = -99.0
        self._noise = 0.0
        self._noise_t = -99.0

    def _aim_noise(self, now):
        if not self.jitter:
            return 0.0
        if now - self._noise_t > 0.9:
            self._noise_t = now
            target = self.rng.uniform(-2.5, 2.5)
            self._noise += (target - self._noise) * 0.6      # drifts, never jumps
        return self._noise

    def apply(self, act):
        """-> (left, right, forward, reverse) to hold for this tick."""
        now = self.clock()
        if act.err is None or act.reverse:
            self.reset()
            return act.left, act.right, act.forward, act.reverse
        err = act.err + self._aim_noise(now)
        mag = abs(err)

        if now < self._pulse_until:                          # a pulse is under way: keep it, whatever the latest decision says
            turning = self._pulse_dir
            fwd = act.forward and mag < FORWARD_WHILE_TURNING * 1.3
            return turning > 0, turning < 0, fwd, False
        if self._pulse_dir:
            self._last_dir, self._last_end = self._pulse_dir, now
            self._pulse_dir = 0
            self._coast_until = now + COAST

        coasting = now < self._coast_until
        if not coasting and mag > DEADBAND:
            d = 1 if err > 0 else -1
            flipping = self._last_dir and d != self._last_dir and now - self._last_end < FLIP_HOLD and mag < 45.0
            if not flipping:
                dur = min(max(mag / TURN_RATE, MIN_PULSE), MAX_PULSE)
                if self.jitter:
                    dur *= self.rng.uniform(0.9, 1.1)
                self._pulse_dir, self._pulse_until = d, now + dur
                return d > 0, d < 0, act.forward and mag < FORWARD_WHILE_TURNING, False
        return False, False, act.forward and mag < FORWARD_WHEN_COASTING, False
