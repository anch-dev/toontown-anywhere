"""Buying the gags a delivery task asks for. The Gag Shop sells one gag per jellybean through the client's own
'inventory-selection' event, so the plan picks one at a time and judges progress from the inventory count."""
import time


class PurchasePlan:
    def __init__(self, quest_id, track, level, need, clock=time.monotonic, gap=1.0, max_picks=20, stall_picks=3):
        self.quest_id, self.track, self.level, self.need = quest_id, track, level, need
        self.clock, self.gap, self.max_picks, self.stall_picks = clock, gap, max_picks, stall_picks
        self.picks = 0
        self._last = None
        self._stalled = 0
        self._next_at = 0.0

    def step(self, have):
        """-> ('done', None) | ('pick', (track, level)) | ('wait', None) | ('fail', reason)"""
        if have >= self.need:
            return ("done", None)
        now = self.clock()
        if now < self._next_at:
            return ("wait", None)
        if self._last is not None:
            self._stalled = self._stalled + 1 if have <= self._last else 0
        self._last = have
        if self._stalled >= self.stall_picks:
            return ("fail", "cannot buy more of this gag (not enough jellybeans, pouch full, or the gag is not unlocked yet)")
        if self.picks >= self.max_picks:
            return ("fail", "gave up buying after %d tries" % self.picks)
        self.picks += 1
        self._next_at = now + self.gap
        return ("pick", (self.track, self.level))
