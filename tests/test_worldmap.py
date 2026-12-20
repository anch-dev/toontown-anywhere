"""The learned world map: routes over real links, where to search for a wanted Cog, and persistence."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "web" / "game"))
from anywhere_agent.worldmap import MISS_COOLDOWN, SIGHT_TTL, WorldMap, cog_matches, hood_of, is_playground, is_street  # noqa: E402

COG_M = {"name": "bf", "dept": "m", "level": 4, "skele": False}
COG_S = {"name": "cc", "dept": "s", "level": 2, "skele": False}


def dd():
    """Donald's Dock as the bot would learn it: playground 1000 linking the three streets, plus a hop to Daisy's via 1301."""
    m = WorldMap()
    m.observe(1000, [1100, 1200, 1300], [], 0, "Donald's Dock")
    m.observe(1100, [1000], [COG_M, COG_M], 10, "Barnacle Boulevard")
    m.observe(1200, [1000], [COG_S], 20, "Seaweed Street")
    m.observe(1300, [1000, 5100], [], 30, "Lighthouse Lane")
    return m


class ZoneHelpers(unittest.TestCase):
    def test_classification(self):
        self.assertEqual(hood_of(1301), 1000)
        self.assertTrue(is_playground(1000) and not is_playground(1100))
        self.assertTrue(is_street(1100) and is_street(1225) and not is_street(1000) and not is_street(1514))


class RouteTests(unittest.TestCase):
    def test_edges_are_two_way(self):
        m = dd()
        self.assertIn(1000, m.edges[1100])
        self.assertIn(1100, m.edges[1000])

    def test_multi_hop_route_over_learned_links(self):
        m = dd()
        self.assertEqual(m.route(1100, 1300), [1100, 1000, 1300])
        self.assertEqual(m.next_hop(1100, 5100), 1000)
        self.assertEqual(m.hops(1100, 5100), 3)

    def test_unknown_destination_has_no_route(self):
        self.assertIsNone(dd().route(1100, 9100))
        self.assertIsNone(dd().next_hop(1100, 9100))


class SearchTests(unittest.TestCase):
    def want_m(self, m, current, now, **kw):
        return m.candidates(current, now, sight_match=lambda s: cog_matches({"type": "m", "min_level": 3}, s), dept="m", min_level=3, **kw)

    def test_a_recent_matching_sighting_comes_first(self):
        c = self.want_m(dd(), 1000, 100)
        self.assertEqual(c[0][0], 1100)
        self.assertEqual(c[0][1], 0)
        self.assertIn("2 matching", c[0][2])

    def test_unscanned_streets_come_before_streets_already_checked(self):
        c = dict((z, p) for z, p, _ in self.want_m(dd(), 1000, 100))
        self.assertEqual(c[1100], 0)
        self.assertEqual(c[1200], 9)          # scanned 80 s ago without a match: leave it alone
        self.assertEqual(c[1300], 9)
        m = dd()
        m.observe(1000, [1400], [], 90, None)  # a newly seen street nobody has scanned
        c2 = self.want_m(m, 1000, 100)
        self.assertEqual([x for x in c2 if x[0] == 1400][0][1], 1)

    def test_streets_scanned_without_a_match_wait_out_a_cooldown_then_return(self):
        m = dd()
        c = dict((z, p) for z, p, _ in self.want_m(m, 1000, 20 + MISS_COOLDOWN + 1 + SIGHT_TTL))
        self.assertEqual(c[1200], 2)          # stale now: Cogs respawn, so it is worth another look

    def test_stale_sightings_do_not_count_as_matches(self):
        c = self.want_m(dd(), 1000, 10 + SIGHT_TTL + 5)
        self.assertEqual([p for z, p, _ in c if z == 1100][0], 2)

    def test_the_current_street_and_rejected_zones_are_excluded(self):
        m = dd()
        z = [x[0] for x in m.candidates(1100, 100, zone_ok=lambda z: z != 1200)]
        self.assertNotIn(1100, z)
        self.assertNotIn(1200, z)

    def test_nearer_streets_first_among_equals(self):
        m = WorldMap()
        m.observe(1000, [1100, 1200], [], 0)
        m.observe(1100, [1000, 2100], [], 1)
        m.observe(2000, [2100], [], 1)
        c = [z for z, p, _ in m.candidates(1000, 5)]
        self.assertLess(c.index(1200) if 1200 in c else 99, c.index(2100))

    def test_department_affinity_breaks_ties_between_unscanned_streets(self):
        m = WorldMap()
        m.observe(1000, [1100], [], 0)
        m.observe(1100, [1000], [COG_M] * 5, 1)
        m.observe(2000, [2100], [], 0)
        m.observe(5000, [5100], [], 0)
        m.hood_depts[5000] = {"m": 9}
        c = [z for z, p, _ in m.candidates(1000, 2, dept="m") if z in (2100, 5100)]
        self.assertEqual(c[0], 5100)

    def test_notes_drive_searches_that_have_no_per_cog_sightings(self):
        m = dd()
        m.note(1200, "bldg:7", True, 50)
        c = m.candidates(1000, 60, note_key="bldg:7")
        self.assertEqual(c[0][0], 1200)
        self.assertEqual(c[0][1], 0)
        m.note(1200, "bldg:7", False, 70)
        c2 = {z: p for z, p, _ in m.candidates(1000, 80, note_key="bldg:7")}
        self.assertEqual(c2[1200], 9)


class SteppingStoneTests(unittest.TestCase):
    def test_a_street_with_an_unvisited_exit_sends_the_bot_through_it(self):
        m = WorldMap()
        m.observe(1100, [1000], [], 0)                         # the bot only knows the street it started in
        c = m.candidates(1100, 10, zone_ok=lambda z: z == 1200)  # the task wants street 1200 specifically
        self.assertEqual(c[0][0], 1000)
        self.assertIn("unexplored exit", c[0][2])

    def test_a_visited_playground_is_no_longer_a_stepping_stone(self):
        m = WorldMap()
        m.observe(1100, [1000], [], 0)
        m.observe(1000, [1100, 1200], [], 5)
        z = [x[0] for x in m.candidates(1100, 10)]
        self.assertNotIn(1000, z)
        self.assertIn(1200, z)


class PersistenceTests(unittest.TestCase):
    def test_round_trip_through_json(self):
        m = dd()
        m.note(1200, "k", True, 5)
        back = WorldMap.from_dict(json.loads(json.dumps(m.to_dict())))
        self.assertEqual(back.route(1100, 5100), [1100, 1000, 1300, 5100])
        self.assertEqual(back.zones[1100]["c"][0][:2], ["bf", "m"])
        self.assertEqual(back.names[1100], "Barnacle Boulevard")
        self.assertEqual(back.zones[1200]["n"]["k"][0], 5)

    def test_damaged_data_gives_an_empty_map_not_a_crash(self):
        self.assertEqual(WorldMap.from_dict({"e": {"x": "y"}}).edges, {})
        self.assertEqual(WorldMap.from_dict(None).edges, {})

    def test_size_is_bounded(self):
        m = WorldMap()
        for i in range(400):
            m.observe(1000 + 100 * (i % 7) + i, [], [], i)
        self.assertLessEqual(len(m.zones), 160)


class MatchTests(unittest.TestCase):
    def test_department_name_level_and_skelecog(self):
        self.assertTrue(cog_matches({"type": "m", "min_level": 3}, COG_M))
        self.assertFalse(cog_matches({"type": "m", "min_level": 5}, COG_M))
        self.assertFalse(cog_matches({"type": "s"}, COG_M))
        self.assertTrue(cog_matches({"type": "bf"}, COG_M))
        self.assertFalse(cog_matches({"type": "cc"}, COG_M))
        self.assertFalse(cog_matches({"skele": True}, COG_M))
        self.assertTrue(cog_matches({}, COG_M))


if __name__ == "__main__":
    unittest.main()
