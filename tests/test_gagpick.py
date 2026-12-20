"""Gag choice, using the game's real damage and accuracy tables (ToontownBattleGlobals.AvPropDamage / AvPropAccuracy)."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "web" / "game"))
from anywhere_agent.gagpick import ATTACK_TRACKS, Gag, GagPrefs, choose  # noqa: E402

# (min, max) damage per level, straight from the game source
DMG = {3: [(3, 4), (5, 7), (9, 11), (14, 16), (19, 21), (25, 50), (90, 90)],
       4: [(4, 6), (8, 10), (14, 17), (24, 27), (36, 40), (48, 100), (120, 120)],
       5: [(3, 4), (6, 8), (10, 12), (18, 21), (27, 30), (36, 80), (105, 105)],
       6: [(10, 10), (18, 18), (30, 30), (45, 45), (60, 60), (85, 170), (180, 180)]}
ACC = {3: 95, 4: 75, 5: 95, 6: 50}
THROW_NAMES = ["cupcake", "fruit pie slice", "cream pie slice", "whole fruit pie", "whole cream pie", "birthday cake", "wedding cake"]


def name(t, l):
    return THROW_NAMES[l] if t == 4 else "t%d l%d" % (t, l)


def gags(stock, tracks=ATTACK_TRACKS, exp="mid"):
    out = []
    for t in tracks:
        for l in range(7):
            n = stock.get((t, l), 0)
            lo, hi = DMG[t][l]
            d = {"min": lo, "max": hi, "mid": (lo + hi) // 2}[exp]
            out.append(Gag(t, l, n, d, ACC[t], t == 3))
    return out


def full(tracks=ATTACK_TRACKS, n=3):
    return gags({(t, l): n for t in tracks for l in range(7)}, tracks)


class GagPickTests(unittest.TestCase):
    def test_birthday_cake_not_wedding_cake_when_it_is_enough(self):
        c = choose([{"hp": 42}], full((4,)), GagPrefs(enabled=(4,)), name)
        self.assertEqual((c.track, c.level), (4, 5), c.reason)          # birthday cake
        self.assertIn("wedding cake kept in reserve", c.reason)

    def test_the_cheapest_killer_is_used_not_the_strongest(self):
        c = choose([{"hp": 20}], full((4,)), GagPrefs(enabled=(4,)), name)
        self.assertEqual(c.level, 3, c.reason)                          # whole fruit pie (24-27) already finishes 20 hp; nothing bigger is spent
        self.assertIn("saved birthday cake", c.reason)

    def test_uber_is_used_only_when_nothing_else_can_do_the_job(self):
        stock = {(4, 6): 2, (4, 0): 5}
        c = choose([{"hp": 110}], gags(stock, (4,)), GagPrefs(enabled=(4,)), name)
        self.assertEqual(c.level, 6, c.reason)
        c2 = choose([{"hp": 4}], gags(stock, (4,)), GagPrefs(enabled=(4,)), name)
        self.assertEqual(c2.level, 0, c2.reason)

    def test_uber_reserve_can_be_switched_off(self):
        c = choose([{"hp": 30}], full((4,)), GagPrefs(enabled=(4,), reserve_uber=False, mode="strongest"), name)
        self.assertEqual(c.level, 6)

    def test_group_gag_wins_when_it_finishes_several_cogs(self):
        cogs = [{"hp": 10}, {"hp": 12}, {"hp": 14}]
        c = choose(cogs, full(), GagPrefs(), name)
        self.assertEqual(c.track, 3, c.reason)                          # sound level 3 hits 14-16 on every Cog
        self.assertIsNone(c.target)

    def test_single_target_goes_for_the_weakest_cog(self):
        cogs = [{"hp": 40}, {"hp": 8}, {"hp": 30}]
        c = choose(cogs, full((4,)), GagPrefs(enabled=(4,)), name)
        self.assertEqual(c.target, 1)

    def test_dead_cogs_are_ignored(self):
        c = choose([{"hp": 0}, {"hp": 15}], full((4,)), GagPrefs(enabled=(4,)), name)
        self.assertEqual(c.target, 1)

    def test_train_mode_uses_the_chosen_track_at_a_sensible_level(self):
        c = choose([{"hp": 30}], full(), GagPrefs(mode="train", train=5), name)
        self.assertEqual(c.track, 5, c.reason)
        self.assertEqual(c.level, 5, c.reason)                          # squirt 36-80 (58) <= 2 x 30 hp: highest level that is not wasteful

    def test_train_mode_does_not_waste_a_huge_gag_on_a_tiny_cog(self):
        c = choose([{"hp": 6}], full(), GagPrefs(mode="train", train=5), name)
        self.assertLessEqual(c.level, 2, c.reason)

    def test_train_mode_falls_back_when_the_track_is_out(self):
        stock = {(4, 3): 4}
        c = choose([{"hp": 20}], gags(stock), GagPrefs(mode="train", train=5), name)
        self.assertEqual(c.track, 4)

    def test_disabled_tracks_are_never_used(self):
        c = choose([{"hp": 20}], full(), GagPrefs(enabled=(5, 6)), name)
        self.assertIn(c.track, (5, 6))

    def test_track_order_breaks_ties(self):
        stock = {(4, 3): 2, (5, 3): 2}
        a = choose([{"hp": 15}], gags(stock), GagPrefs(order=(4, 5, 6, 3)), name)     # both a throw and a squirt level 3 finish 15 hp
        b = choose([{"hp": 15}], gags(stock), GagPrefs(order=(5, 4, 6, 3)), name)
        self.assertEqual((a.track, b.track), (4, 5))

    def test_nothing_kills_so_it_chips_with_the_best_value(self):
        c = choose([{"hp": 500}], full(), GagPrefs(), name)
        self.assertIn("no gag finishes", c.reason)
        self.assertLess(c.level, 6)

    def test_no_stock_or_no_cogs(self):
        self.assertIsNone(choose([{"hp": 20}], gags({}), GagPrefs(), name))
        self.assertIsNone(choose([{"hp": 0}], full(), GagPrefs(), name))

    def test_preferences_round_trip_and_bad_data_is_safe(self):
        p = GagPrefs(mode="train", order=(5, 4), enabled=(4, 5), train=5, reserve_uber=False)
        q = GagPrefs.from_dict(p.to_dict())
        self.assertEqual((q.mode, q.train, q.reserve_uber, sorted(q.enabled)), ("train", 5, False, [4, 5]))
        self.assertEqual(GagPrefs.from_dict({"mode": "nonsense", "train": 99}).mode, "efficient")
        self.assertEqual(GagPrefs.from_dict(None).mode, "efficient")

    def test_the_old_behaviour_would_have_picked_the_wedding_cake(self):
        old = max((g for g in full((4,))), key=lambda g: g.level)
        self.assertEqual(old.level, 6)                                  # what battle_choice.pick_attack did: always the highest


if __name__ == "__main__":
    unittest.main()
