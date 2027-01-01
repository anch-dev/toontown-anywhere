"""The bot brain: one tick per frame. Starts PAUSED; F8 / the BOT button toggles; any human input pauses it at once."""
import math
import time
from collections import deque

from anywhere_agent import activities, battle_choice, gagpick, gags, nav, quest_view, steer, turnin, worldmap
from anywhere_agent.stuck import StuckDetector
from anywhere_agent.takeover import HumanGuard

CTRL = ("forward", "turnLeft", "turnRight")


class Agent:
    def __init__(self, world, hud=None, clock=time.monotonic, low_hp_frac=0.3, log=None, store=None, rng=None, wall=None):
        self.world, self.hud, self.clock = world, hud, clock
        self.store = store                 # persistent settings (browser localStorage in the game)
        self.gag_prefs = gagpick.GagPrefs.from_dict(store.load("gag_prefs") if store else None)
        self._pending_target = None
        self._wall = wall or time.time      # wall-clock seconds: sightings must stay comparable across sessions
        self.map = worldmap.WorldMap.from_dict(store.load("map2") if store else None)
        self._scan_zone, self._scan_at, self._saved_at = None, -99.0, 0.0
        self.verbose = bool(store.load("verbose", True)) if store else True
        self._vbucket = deque(maxlen=60)
        self._vdropped = 0
        self.stats = {"battles": 0, "attacks": 0, "tunnels": 0, "treasures": 0, "giveups": 0, "turnins": 0}
        self._started = self.clock()
        self._stats_at = self.clock()
        self._last_nav_status = ""
        self._explored = {}                # zone -> ids of the street's waypoints already walked to or past
        self._zones, self._zones_at = [], -99.0
        self._expect_until = 0.0           # until when a zone change is the bot's own doing (it took a tunnel or door on purpose)
        self._interior_intended = True
        self.stats["accidents"] = 0
        self.auto_fish = False
        self.stats["casts"] = 0
        self.stats["fish_sold"] = 0
        self._fish_status = ""
        self._engage_since = None
        self._selling = 0                  # fish being sold while the Fisherman's window is pending
        self._tank_seen = None             # bucket count last looked at, to notice catches
        self.stats["fish_caught"] = 0
        self._was_battle = False
        self._sink = log                   # called with each diagnostic line (the app's shareable log); None in tests
        self._last_line = ("", -99.0)
        self._beat_at = 0.0
        self.low_hp_frac = low_hp_frac
        self.paused = True
        self.goal = None                 # ("point", x, y, z) | ("npc", npc_id)
        self.auto_quests = False
        self.auto_battle = True
        self.auto_cog_grind = False
        self.selected_quest_id = None
        self._visited_zones = set()
        self.held = set()
        self.stuck = StuckDetector(clock=clock)
        self.guard = HumanGuard(world.input_is_set, world.physical_down)
        self.log = deque(maxlen=7)
        self._recover_until = 0.0
        self._recoveries = 0
        self._battle_seen = None
        self._battle_retry_at = 0.0
        self._status = ""
        self._manual_guard_after = 0.0
        self._blocked = {}                 # quest_id -> why the bot cannot do it (shown in the menu)
        self._purchase = None              # gags.PurchasePlan while a delivery task needs gags bought
        self._pickup = activities.PickupLimiter(clock)
        self._wait = activities.Waiter(480.0, clock)   # time spent in a state the bot cannot act in (loading, minigame...)
        self._interior_since = None
        self._nav = nav.Navigator(clock)
        self._steer = steer.Humanizer(clock, rng=rng)
        self._nav_goal = None
        self._nav_act = None
        self._nav_t = -1.0
        self._ignored = {}                 # goal key -> time until which the bot will not try that target again
        self._abandons = []                # times of recent give-ups, to stop when nothing is reachable
        self._lost_since = None
        self._plan_note = ""
        self._last_idle = ""
        self._resting = False
        self._rest_since = 0.0
        self._rest_hp = (0, 0.0)
        self._rest_denied_until = 0.0

    # ---- control surface ----
    def _emit(self, line):
        if self._sink is not None:
            try:
                self._sink("[bot] " + line)
            except Exception:
                pass

    def vlog(self, cat, msg):
        """Verbose diagnostics (always written to the shareable bot log while verbose is on; never shown on screen). Rate limited."""
        if not self.verbose or self._sink is None:
            return
        now = self.clock()
        while self._vbucket and now - self._vbucket[0] > 10.0:
            self._vbucket.popleft()
        if len(self._vbucket) >= 45:
            self._vdropped += 1
            return
        self._vbucket.append(now)
        if self._vdropped:
            self._emit("(%d verbose lines dropped: too many at once)" % self._vdropped)
            self._vdropped = 0
        self._emit("%s: %s" % (cat, msg))

    def say(self, msg):
        self.log.append(msg)
        now = self.clock()
        if msg != self._last_line[0] or now - self._last_line[1] > 3.0:
            self._last_line = (msg, now)
            self._emit(msg)

    def toggle(self):
        self.resume() if self.paused else self.pause("hotkey")

    def pause(self, why):
        if not self.paused:
            self.paused = True
            self._release()
            self.say("PAUSED: " + why)

    def resume(self):
        self.paused = False
        self._manual_guard_after = self.clock() + 0.35
        self._recoveries = 0
        self.stuck.reset()
        self._nav.reset()
        self._abandons = []
        self.say("AUTO on")

    def toggle_auto_quests(self):
        self.auto_quests = not self.auto_quests
        self.goal = None
        self.say("Auto tasks " + ("enabled" if self.auto_quests else "disabled"))

    def toggle_auto_battle(self):
        self.auto_battle = not self.auto_battle
        self.say("Auto battles " + ("enabled" if self.auto_battle else "disabled"))

    def toggle_auto_cog_grind(self):
        self.auto_cog_grind = not self.auto_cog_grind
        self.goal = None
        self.say("Cog grinding " + ("enabled" if self.auto_cog_grind else "disabled"))

    def quest_summary(self):
        return self.world.quest_summary()

    def quest_options(self):
        options = ["All active tasks"]
        for entry in quest_view.parse(self.world.raw_quests()):
            quest = self.world.quest(entry.quest_id)
            try:
                title = quest.getString() if quest is not None else "Task"
            except Exception:
                title = "Task"
            title = title if len(title) <= 42 else title[:39] + "..."
            options.append("%s | %s" % (entry.quest_id, title))
        return options

    def select_task_label(self, label):
        if not label or label == "All active tasks":
            self.selected_quest_id = None
        else:
            try:
                self.selected_quest_id = int(str(label).split("|", 1)[0].strip())
            except Exception:
                self.selected_quest_id = None
        self.goal = None
        self.say("Task selection: " + (str(self.selected_quest_id) if self.selected_quest_id is not None else "all active tasks"))

    # ---- menu summaries ----
    def status_summary(self):
        w = self.world
        try:
            hp, mx = w.hp()
            zone = w.current_canonical_zone()
            here = "%s (zone %s)" % (self.map.names.get(zone, "?"), zone) if zone is not None else "?"
        except Exception:
            hp, mx, here = 0, 0, "?"
        goal = self.goal[0] if self.goal else "none"
        full = int(10 * hp / float(max(1, mx)))
        bar = "#" * full + "-" * (10 - full)
        lines = ["PAUSED" if self.paused else "RUNNING", "Laff [%s] %d/%d%s" % (bar, hp, mx, "  (resting)" if self._resting else ""),
                 "Here: %s" % here, "Goal: %s" % goal, "Doing: %s" % (self._status or "-")]
        if self._plan_note:
            lines.append("Plan: %s" % self._plan_note)
        return "\n".join(lines)

    def session_summary(self):
        s = self.stats
        mins = int((self.clock() - self._started) // 60)
        return "Running %d min\nBattles %d  |  gags thrown %d\nTunnels %d  |  treasures %d  |  turn-ins %d\nTargets given up %d  |  accidental entries %d  |  zones known %d\nCasts %d  |  caught %d  |  fish sold %d" % (
            mins, s["battles"], s["attacks"], s["tunnels"], s["treasures"], s["turnins"], s["giveups"], s["accidents"], len(self.map.zones), s["casts"], s["fish_caught"], s["fish_sold"])

    def gag_summary(self):
        p = self.gag_prefs
        w = self.world
        tn = w.gag_track_name if hasattr(w, "gag_track_name") else (lambda t: str(t))
        lines = ["Strategy: %s   Top gag reserve: %s" % (p.mode, "on" if p.reserve_uber else "off"),
                 "Order: %s" % " > ".join(tn(t) for t in p.order if t in p.enabled),
                 "Training: %s" % ("nothing" if p.train is None else tn(p.train))]
        try:
            by = {}
            for g in (w.gag_stats() if hasattr(w, "gag_stats") else []):
                by.setdefault(g.track, []).append("L%d x%d" % (g.level, g.count))
            for t in sorted(by):
                lines.append("%s: %s" % (tn(t), " ".join(by[t])))
        except Exception:
            pass
        return "\n".join(lines)

    def map_summary(self):
        w = self.world
        zone = w.current_canonical_zone() if hasattr(w, "current_canonical_zone") else None
        now = self._wall()
        out = ["In: %s (zone %s)" % (self.map.names.get(zone, "?"), zone),
               "Known: %d zones, %d streets, %d tunnel links" % (len(self.map.zones), len(self.map.known_streets()), sum(len(v) for v in self.map.edges.values()) // 2)]
        rows = []
        for z in self.map.known_streets():
            info = self.map.zones.get(z)
            if not info or info["t"] is None:
                rows.append((9e9, "%s: not scanned" % self.map.names.get(z, z)))
                continue
            by = {}
            for c in info["c"]:
                by[c[1]] = by.get(c[1], 0) + 1
            rows.append((now - info["t"], "%s: %ds ago, %d Cog(s) %s" % (self.map.names.get(z, z), now - info["t"], len(info["c"]), by or "")))
        for _, r in sorted(rows)[:9]:
            out.append(r)
        if self._plan_note:
            out.append("Search: %s" % self._plan_note)
        return "\n".join(out)

    def toggle_verbose(self):
        self.verbose = not self.verbose
        if self.store:
            self.store.save("verbose", self.verbose)
        self.say("verbose logging %s" % ("on" if self.verbose else "off"))

    def scan_now(self):
        self._scan_at = -99.0
        try:
            self._scan_tick()
            self.say("scanned this zone")
        except Exception as e:
            self.say("scan failed: %r" % (e,))

    def forget_map(self):
        self.map = worldmap.WorldMap()
        if self.store:
            self.store.save("map2", self.map.to_dict())
        self.say("forgot the learned map")

    def activity_summary(self):
        last = self.log[-1] if self.log else "No recent activity"
        blocked = "; ".join("task %s: %s" % kv for kv in list(self._blocked.items())[:2])
        return "Bot: %s | Tasks: %s | Battles: %s | Cog grind: %s\n%s%s" % (
            "PAUSED" if self.paused else "RUNNING",
            "ON" if self.auto_quests else "OFF",
            "ON" if self.auto_battle else "OFF",
            "ON" if self.auto_cog_grind else "OFF",
            last, ("\nNot automated: " + blocked) if blocked else "")

    def goto(self, x, y, z=0.0):
        self.goal = ("point", x, y, z)
        self.say("goal: point %.0f,%.0f" % (x, y))

    def goto_npc(self, npc_id):
        self.goal = ("npc", npc_id)
        self.say("goal: npc %s" % npc_id)

    # ---- inputs ----
    def _hold(self, name, on):
        if on and name not in self.held:
            self.world.input_set(name, True)
            self.held.add(name)
        elif not on and name in self.held:
            self.world.input_set(name, False)
            self.held.discard(name)

    def _release(self):
        for n in list(self.held):
            self._hold(n, False)
        self._steer.reset()

    # ---- tick ----
    def tick(self):
        w = self.world
        if not w.ready():
            return
        if not self.paused and self.clock() >= self._manual_guard_after and self.guard.human_active(self.held):
            why = (getattr(self.world, "last_human", "") or "movement input") if self.guard.reason == "physical" else self.guard.reason
            self.pause("human input (%s) - press START to resume" % why)
        if self.paused:
            self._release()
            self._status = "PAUSED"
            return self._draw(None)
        state = w.place_state()
        self._stats_tick()
        if state == "battle":
            if not self._was_battle:
                self.stats["battles"] += 1
                self.vlog("battle", "battle started (laff %d/%d)" % w.hp())
            self._was_battle = True
            self._release()
            if self.auto_battle:
                self._battle_tick()
                self._status = "BATTLE (AUTO)"
            else:
                self._status = "BATTLE (MANUAL)"
            return self._draw(None)
        if self._was_battle:
            self.vlog("battle", "battle over (laff %d/%d)" % w.hp())
        self._was_battle = False
        self._battle_seen = None
        if self._purchase is not None and state == "purchase":
            self._release()
            return self._purchase_tick()
        if self.auto_quests:
            npc_status = w.npc_interaction_tick(self.selected_quest_id)
            if npc_status:
                self._status = npc_status
                return self._draw(None)
            fish_task = self._fish_task()
            if fish_task and (w.active_fishing_spot() is not None or w.fishing_entry_pending()):
                self._status = w.fish_task_tick(*fish_task)
                return self._draw(None)
        self._catch_watch()
        if not self.auto_fish and self.goal is None and state == "purchase" and hasattr(w, "sell_fish"):
            count = w.fish_tank()[0]
            if w.sell_fish():
                self.say("selling %d fish to the Fisherman" % count)
        if self.auto_fish:
            status = self._fishing_tick()
            if status is not None:
                self._release()
                self._status = status
                self._wait.reset()
                return self._draw(None)
        if state not in ("walk", "swim"):
            # loading screens, minigames, the trolley, shops, dialogs: nothing to steer, so hold no controls and wait
            self._release()
            self._status = "busy: %s" % (state or "loading")
            self._wait.tick()
            if self._wait.expired():
                self.pause("stuck waiting in state %r for over %d minutes - please take over" % (state, self._wait.limit // 60))
            return self._draw(None)
        self._wait.reset()
        self._scan_tick()
        if w.in_toon_interior():
            if self._interior_since is None:
                self._interior_since = self.clock()
                self._interior_intended = self.clock() < self._expect_until
        else:
            self._interior_since = None
        self._prune_ignored()
        w.exclude_ids = self._ignored_ids()
        if self.goal is None and (self.auto_quests or self.auto_cog_grind or self.auto_fish):
            self._status = ""
            self._plan_note = ""
            self.goal = self._fishing_goal() if self.auto_fish else self._quest_goal()
            if self.paused:
                return self._draw(None)
            self._plan_note = self._plan_note or self._status
        if self.goal != self._nav_goal:
            self.vlog("plan", "goal %s -> %s (%s)" % (self._nav_goal[0] if self._nav_goal else "none", self.goal[0] if self.goal else "none", self._plan_note or self._status or "-"))
            self._nav.reset(keep_map=True)
            self._nav_goal, self._nav_act, self._lost_since = self.goal, None, None
        target = self._target_pos()
        if target is None:
            self._release()
            if self.goal is None:
                self._status = self._idle_reason()
                if self._status != self._last_idle:
                    self._last_idle = self._status
                    self.say("no goal: " + self._status)
            else:
                self._status = "waiting: target not loaded"
                if self._lost_since is None:
                    self._lost_since = self.clock()
                elif self.clock() - self._lost_since > (1.5 if self.goal[0] in ("object", "trolley", "fishspot", "treasure") else 6.0):
                    self.say("target disappeared, dropping the goal")
                    self.goal = None
            return self._draw(None)
        self._lost_since = None
        self._walk(target)
        return self._draw(target)

    def _draw(self, target):
        hp, mx = self.world.hp() if self.world.ready() else (0, 0)
        status = "%s | hp %s/%s | goal %s" % (self._status, hp, mx, self.goal)
        now = self.clock()
        if self._sink is not None and not self.paused and now - self._beat_at >= 20.0:
            self._beat_at = now
            try:
                self._emit("hb pos %.0f,%.0f h %.0f | %s | walls known %d" % (*self.world.pos()[:2], self.world.heading(), status, len(self._nav.walls)))
            except Exception:
                self._emit("hb " + status)
        if self.hud:
            self.hud.update(status, list(self.log), target, self.world.pos())
        return status

    def _fish_task(self):
        for entry in quest_view.parse(self.world.raw_quests()):
            if self.selected_quest_id is not None and entry.quest_id != self.selected_quest_id:
                continue
            quest = self.world.quest(entry.quest_id)
            if quest is None or quest.__class__.__name__ != "RecoverItemQuest":
                continue
            try:
                from toontown.quest import Quests
                if quest.getHolder() == Quests.AnyFish:
                    return entry, quest
            except Exception:
                pass
        return None

    def _route_to_zone(self, zone_id, fresh=False):
        """Next tunnel toward `zone_id`. fresh=True ignores the roaming bookkeeping (going back to a place already visited is the point)."""
        current = self.world.current_canonical_zone()
        if current is not None and not fresh:
            self._visited_zones.add(current)
        if fresh:
            route = self.world.navigation_goal(zone_id, avoid_zones=set())
            if route is None:
                return None
            origin, event, next_zone = route
            self.say("travel route -> zone %s" % next_zone)
            return ("tunnel", origin, event, next_zone)
        route = self.world.navigation_goal(zone_id, avoid_zones=self._visited_zones)
        if route is None and (not isinstance(zone_id, int) or zone_id <= 0):
            self._visited_zones = {current} if current is not None else set()
            route = self.world.navigation_goal(zone_id, avoid_zones=self._visited_zones)
        if route is None:
            return None
        origin, event, next_zone = route
        self._visited_zones.add(next_zone)
        self.say("travel route -> zone %s" % next_zone)
        return ("tunnel", origin, event, next_zone)

    # ---- map: scanning and searching ----
    def _stats_tick(self):
        """A one-line session summary in the log every minute, so a shared log shows what the bot did overall."""
        now = self.clock()
        if self._sink is None or self.paused or now - self._stats_at < 60.0:
            return
        self._stats_at = now
        self.vlog("stats", self.session_summary().replace("\n", " | "))

    def _scan_tick(self):
        """Learn the zone the toon is in (tunnels and Cogs) when it enters it and every few seconds after; save the map now and then."""
        w = self.world
        zone = w.current_canonical_zone() if hasattr(w, "current_canonical_zone") else None
        if zone is None:
            return
        now = self._wall()
        changed = zone != self._scan_zone
        prev_zone = self._scan_zone
        if not changed and now - self._scan_at < 6.0:
            return
        self._scan_zone, self._scan_at = zone, now
        exits = [e["zone"] for e in w.tunnel_exits()] if hasattr(w, "tunnel_exits") else []
        cogs = w.scan_cogs() if hasattr(w, "scan_cogs") and worldmap.is_street(zone) else []
        name = w.zone_name(zone) if hasattr(w, "zone_name") else str(zone)
        self.map.observe(zone, exits, cogs, now, name)
        self._mark_explored(zone)
        if changed and prev_zone is not None and self.clock() > self._expect_until:
            self.stats["accidents"] += 1
            self.say("entered %s by accident (walked into a trigger) while heading for %s" % (name, self.goal[0] if self.goal else "nothing"))
        if changed:
            by = {}
            for c in cogs:
                by[c["dept"]] = by.get(c["dept"], 0) + 1
            self.vlog("map", "entered %s (zone %s): %d Cog(s) in view %s; tunnels lead to %s; %d zones known" % (
                name, zone, len(cogs), by or "", sorted(set(exits)) or "none seen", len(self.map.zones)))
        if self.store and self.map.dirty and now - self._saved_at > 30.0:
            self._saved_at = now
            self.map.dirty = False
            self.store.save("map2", self.map.to_dict())

    EXPLORE_RADIUS = 16.0     # metres: a street waypoint counts as covered when the toon has been this close

    def _mark_explored(self, zone):
        w = self.world
        if not worldmap.is_street(zone) or not hasattr(w, "street_waypoints"):
            return
        try:
            here = w.pos()
            done = self._explored.setdefault(zone, set())
            for ident, x, y, z in w.street_waypoints():
                if ident not in done and ((x - here[0]) ** 2 + (y - here[1]) ** 2) ** 0.5 <= self.EXPLORE_RADIUS:
                    done.add(ident)
        except Exception:
            pass

    def _explore_street(self, zone, label):
        """Walk the unwalked parts of this street, nearest first. Returns an explore goal, or None once the whole street has been covered."""
        w = self.world
        if not worldmap.is_street(zone) or not hasattr(w, "street_waypoints"):
            return None
        pts = w.street_waypoints()
        if not pts:
            return None
        self._mark_explored(zone)
        done = self._explored.setdefault(zone, set())
        here = w.pos()
        left = [(((x - here[0]) ** 2 + (y - here[1]) ** 2) ** 0.5, ident, (x, y, z)) for ident, x, y, z in pts
                if ident not in done and not self._is_ignored(("explore", (x, y, z), (zone, ident)))]
        if not left:
            return None
        d, ident, pos = min(left)
        self._zones_at = -99.0
        self._avoid_zones()                                     # make sure the zone list is current
        sx, sy = self._safe_point(pos[0], pos[1])
        pos = (sx, sy, pos[2])
        self.say("exploring %s for %s (%d of %d areas covered)" % (self.map.names.get(zone, zone), label, len(done), len(pts)))
        return ("explore", pos, (zone, ident))

    def _travel_to(self, zone):
        """A tunnel goal toward `zone`: over the learned links when they reach it, else the hub-and-spoke router."""
        w = self.world
        cur = w.current_canonical_zone()
        hop = self.map.next_hop(cur, zone) if cur is not None else None
        if hop is not None and hasattr(w, "tunnel_exits"):
            exits = [e for e in w.tunnel_exits() if e["zone"] == hop]
            if exits:
                e = min(exits, key=lambda e: e["dist"])
                self.say("travel route -> zone %s (via %s)" % (hop, zone))
                return ("tunnel", e["origin"], e["event"], hop)
        return self._route_to_zone(zone, fresh=True)

    def _search_for(self, key, zone_ok, sight_match, dept, min_level, label):
        """No match in this street: pick the most promising other street (recent sighting, else unexplored, else stale) and head there."""
        w = self.world
        cur = w.current_canonical_zone()
        now = self._wall()
        if cur is not None and zone_ok(cur):
            # a street's Cogs only load as the toon walks near them: cover the whole street before calling it empty
            goal = self._explore_street(cur, label)
            if goal is not None:
                return goal
        if cur is not None:
            self.map.note(cur, key, False, now)
            self.vlog("search", "%s: %s is fully scanned and has none" % (label, self.map.names.get(cur, cur)))
        cands = self.map.candidates(cur, now, zone_ok=zone_ok, sight_match=sight_match, note_key=key, dept=dept, min_level=min_level)
        self.vlog("search", "%s: %d candidate street(s) %s" % (label, len(cands), [(z, p) for z, p, _ in cands[:5]]))
        for zone, prio, why in cands[:8]:
            if prio == 9:
                break                                       # everything left was just checked: wait for Cogs to spawn instead of shuttling
            goal = self._travel_to(zone)
            if goal is not None:
                self.say("searching for %s in %s: %s" % (label, self.map.names.get(zone, zone), why))
                return goal
        if cands and cands[0][1] == 9:
            self._status = "searched every known street for %s; waiting for some to appear" % label
        return None

    def _search_cogs(self, quest):
        w = self.world
        m = w.cog_matcher(quest) if hasattr(w, "cog_matcher") else None
        if m is None:
            return None
        spec = m["spec"]
        try:
            cur = w.current_canonical_zone()
            loaded = w.scan_cogs() if hasattr(w, "scan_cogs") else []
            self.vlog("search", "no usable %s here (%s): %d Cog(s) loaded, %d match %s, location ok=%s" % (
                m["label"], self.map.names.get(cur, cur), len(loaded), sum(1 for c in loaded if worldmap.cog_matches(spec, c)), spec, bool(m["zone_ok"](cur))))
        except Exception:
            pass
        dept = spec.get("type") if spec.get("type") in ("c", "l", "m", "s") else None
        goal = self._search_for(m["key"], m["zone_ok"], lambda s: worldmap.cog_matches(spec, s), dept, spec.get("min_level", 1), m["label"])
        if goal is None and not self._status:
            self._status = "no known street has a %s yet; exploring" % m["label"]
        return goal

    # ---- task planning ----
    def _block(self, quest_id, reason):
        if self._blocked.get(quest_id) != reason:
            self._blocked[quest_id] = reason
            self.say("task %s: %s" % (quest_id, reason))

    def _purchase_tick(self):
        w, plan = self.world, self._purchase
        kind, arg = plan.step(w.num_item(plan.track, plan.level))
        if kind == "pick":
            w.purchase_select(*arg)
            self.say("buying gag track %d level %d (%d/%d)" % (arg[0], arg[1], w.num_item(*arg), plan.need))
            self._status = "buying gags"
        elif kind == "done":
            w.purchase_leave()
            self.say("bought the gags for task %s" % plan.quest_id)
            self._purchase = None
            self._status = "leaving the Gag Shop"
        elif kind == "fail":
            w.purchase_leave()
            self._block(plan.quest_id, arg)
            self._purchase = None
            self._status = "gag purchase failed"
        else:
            self._status = "buying gags"
        return self._draw(None)

    def _enter_zone(self, zone):
        """Get into the building (or hood) that holds `zone`: by its door when loaded, else through the hood tunnels."""
        if zone is None:
            return None
        door = self.world.door_into_zone(zone)
        if door is not None:
            self.say("entering the building for zone %s" % zone)
            return ("building", door)
        return self._route_to_zone(zone)

    def _go_to_kind(self, kind):
        """HQ officer / tailor / Gag Shop clerk / any NPC: walk to a loaded one, else enter its building."""
        npc = self.world.nearest_npc_of_kind(kind)
        if npc is not None:
            npc_id = getattr(npc, "npcId", None)
            if npc_id is not None:
                return ("npc", npc_id)
        return self._enter_zone(self.world.special_npc_zone(kind))

    def _go_to_turnin(self, to_npc):
        kind = turnin.special_kind(to_npc)
        if kind is not None:
            return self._go_to_kind(kind)
        if self.world.npc(to_npc) is not None:
            return ("npc", to_npc)
        return self._enter_zone(self.world.npc_zone(to_npc))

    def _gag_goal(self, entry, quest):
        w = self.world
        try:
            track, level = quest.getGagType()
            need = quest.getNumGags()
        except Exception:
            self._block(entry.quest_id, "could not read the gag requirement")
            return None
        have = w.num_item(track, level)
        if have >= need:
            self._purchase = None
            goal = self._go_to_turnin(entry.to_npc)
            if goal is None:
                self._status = "have the gags; waiting for the recipient"
            else:
                self.say("have the gags -> deliver")
            return goal
        if self._purchase is None or self._purchase.quest_id != entry.quest_id:
            self._purchase = gags.PurchasePlan(entry.quest_id, track, level, need, clock=self.clock)
        goal = self._go_to_kind("clerk")
        if goal is None:
            self._status = "need %d more gag(s): looking for the Gag Shop" % (need - have)
        else:
            self.say("missing %d gag(s) -> Gag Shop" % (need - have))
        return goal

    def _trolley_goal(self):
        w = self.world
        trolley = w.trolley()
        if trolley is not None:
            self.say("minigame task -> trolley")
            return ("trolley", trolley)
        if not w.in_playground():
            zone = w.hood_zone()
            route = self._route_to_zone(zone, fresh=True) if zone else None
            if route is not None:
                self._status = "heading to the playground for the trolley"
                return route
        self._status = "no trolley in this playground"
        return None

    def _entry_goal(self, entry):
        """The next goal for one active task, or None (with a status or a recorded reason) when it cannot be advanced now."""
        w = self.world
        if w.complete(entry) and entry.to_npc is not None:
            goal = self._go_to_turnin(entry.to_npc)
            if goal is not None:
                self.stats["turnins"] += 1
                self.say("task complete -> turn in")
                return goal
            self._status = "waiting for task turn-in NPC"
            return None
        quest = w.quest(entry.quest_id)
        if quest is None:
            return None
        kind = quest.__class__.__name__
        if kind in ("VisitQuest", "DeliverItemQuest", "TrackChoiceQuest"):
            if entry.to_npc is None:
                return None
            goal = self._go_to_turnin(entry.to_npc)
            if goal is None:
                self._status = "waiting for target NPC zone or NPC load"
            return goal
        combat = kind in ("BuildingQuest", "BuildingNewbieQuest") or kind.startswith(("Cog", "Skelecog", "VP", "CFO", "Supervisor", "Foreman"))
        if combat and self._wants_rest():
            return self._rest_goal()
        if kind in ("BuildingQuest", "BuildingNewbieQuest"):
            door = w.nearest_building_door(quest)
            if door is not None:
                self.say("building task -> matching building")
                return ("building", door)
            route = self._search_for("bldg:%s" % entry.quest_id, getattr(quest, "isLocationMatch", lambda z: True), None, None, 1, "a matching Cog building")
            if route is not None:
                return route
            self._status = self._status or "waiting for matching building in this street"
            return None
        if kind == "DeliverGagQuest":
            return self._gag_goal(entry, quest)
        if kind in ("TrolleyQuest", "MinigameNewbieQuest"):
            return self._trolley_goal()
        boss = ("VPQuest", "VPNewbieQuest", "CFOQuest", "CFONewbieQuest", "SupervisorQuest", "SupervisorNewbieQuest",
                "ForemanQuest", "ForemanNewbieQuest", "RescueQuest", "RescueNewbieQuest")
        try:
            from toontown.quest import Quests
            is_cog_task = isinstance(quest, Quests.CogQuest)
        except Exception:
            is_cog_task = kind.startswith(("Cog", "Skelecog")) or kind in boss
        if is_cog_task and kind in boss:
            self._block(entry.quest_id, "boss objectives are not automated (%s) - do this one by hand" % kind)
            return None
        if is_cog_task and kind != "BuildingQuest":
            target = w.nearest_cog(quest)
            if target is not None:
                self.say("task target -> matching Cog")
                return ("object", target)
            route = self._search_cogs(quest)
            if route is not None:
                return route
            self._status = self._status or "waiting for matching Cog in this street"
            return None
        if kind == "RecoverItemQuest":
            try:
                from toontown.quest import Quests
                if quest.getHolder() == Quests.AnyFish:
                    if self._bucket_full():
                        self.say("bucket full -> selling before more fishing")
                        return self._sell_goal()
                    spot = w.nearest_fishing_spot(quest)
                    if spot is not None:
                        self.say("recovery task -> fishing spot")
                        return ("fishspot", spot)
                    route = self._route_to_zone(quest.getLocation())
                    if route is not None:
                        return route
                    self._status = "waiting for a fishing spot in this area"
                    return None
                if self._wants_rest():
                    return self._rest_goal()
                target = w.nearest_recovery_cog(quest)
                if target is not None:
                    self.say("recovery task -> matching Cog")
                    return ("object", target)
                route = self._search_cogs(quest)
                if route is not None:
                    return route
                self._status = self._status or "waiting for matching recovery Cogs"
            except Exception:
                self._status = "recovery task adapter unavailable"
            return None
        self._block(entry.quest_id, "task type not automated: " + kind)
        return None

    def _interior_exit(self):
        w = self.world
        if not w.in_toon_interior():
            return None
        wait = 4.0 if self._interior_intended else 1.2            # an entry the bot did not choose is left straight away
        if self._interior_since is None or self.clock() - self._interior_since < wait:
            self._status = "inside a building"
            return None
        door = w.interior_exit_door()
        if door is None:
            return None
        self.say("nothing left to do inside -> leaving the building")
        return ("building", door)

    def _quest_goal(self):
        w = self.world
        if w.in_dynamic_zone():
            self._status = "inside an interior; waiting for the current activity to finish"
            return None
        all_entries = quest_view.parse(w.raw_quests())
        entries = all_entries if self.auto_quests else []
        if self.selected_quest_id is not None and self.auto_quests:
            entries = [e for e in entries if e.quest_id == self.selected_quest_id]
            if not entries:
                self.selected_quest_id = None
                self.say("Selected task is no longer active; returning to automatic task order")
                entries = all_entries
        active = {e.quest_id for e in all_entries}
        for gone in [q for q in self._blocked if q not in active]:
            del self._blocked[gone]
        for entry in entries:
            if entry.quest_id in self._blocked:
                continue
            self._status = ""
            goal = self._entry_goal(entry)
            if goal is not None:
                return goal
            if self._status:
                quest = w.quest(entry.quest_id)
                self._status = "task %s (%s): %s" % (entry.quest_id, quest.__class__.__name__ if quest is not None else "unknown", self._status)
                self._plan_note = self._status
        if (self.auto_quests and self.selected_quest_id is None and len(all_entries) < w.quest_carry_limit()
                and self._pickup.can_try(len(all_entries))):
            goal = self._go_to_kind("hq")
            if goal is not None:
                self._pickup.started(len(all_entries))
                self.say("asking an HQ officer for tasks")
                return goal
        if self.auto_cog_grind:
            if self._wants_rest():
                goal = self._rest_goal()
                if goal is not None:
                    return goal
                return self._interior_exit()
            target = w.nearest_cog(None)
            if target is not None:
                self.say("Cog grind -> nearest live Cog")
                return ("object", target)
            route = self._search_cogs(None)
            if route is not None:
                self._status = "searching streets for Cogs"
                return route
            self._status = self._status or "waiting for a live Cog in this area"
        return self._interior_exit()

    def _target_pos(self):
        g = self.goal
        if g is None:
            return None
        if g[0] == "point":
            return (g[1], g[2], g[3])
        if g[0] == "explore":
            return g[1]
        if g[0] in ("object", "trolley", "treasure", "fisherman"):
            try:
                return self.world.obj_pos(g[1])
            except Exception:
                return None
        if g[0] == "building":
            try:
                return self.world.door_pos(g[1])
            except Exception:
                return None
        if g[0] == "fishspot":
            try:
                return self.world.fishing_spot_pos(g[1])
            except Exception:
                return None
        if g[0] == "tunnel":
            try:
                return self.world.tunnel_pos(g[1])
            except Exception:
                return None
        npc = self.world.npc(g[1])
        return self.world.obj_pos(npc) if npc is not None else None

    REST_BELOW = 0.5      # go and rest in a playground below this fraction of laff
    REST_UNTIL = 0.85    # ...and go back to work at this fraction

    def _wants_rest(self):
        w, now = self.world, self.clock()
        hp, mx = w.hp()
        frac = hp / float(max(1, mx))
        if self._resting:
            if frac >= self.REST_UNTIL or now - self._rest_since > 360.0:
                self._resting = False
                self.say("rested (laff %d/%d) - back to work" % (hp, mx))
        elif frac < self.REST_BELOW and now >= self._rest_denied_until:
            self._resting, self._rest_since, self._rest_hp = True, now, (hp, now)
            self.say("laff low (%d/%d) - going to rest in a playground" % (hp, mx))
        return self._resting

    def _rest_goal(self):
        """Where to go to recover: the hood's playground. In a playground, wait (and give up on waiting if laff is not rising)."""
        w, now = self.world, self.clock()
        hp, mx = w.hp()
        if w.in_playground():
            if hp > self._rest_hp[0]:
                self._rest_hp = (hp, now)
            treasure = w.nearest_treasure() if hasattr(w, "nearest_treasure") else None
            if treasure is not None and hp < mx:
                self._rest_hp = (self._rest_hp[0], now)          # heading for a treasure counts as making progress
                self.say("laff %d/%d -> collecting a treasure" % (hp, mx))
                return ("treasure", treasure)
            elif now - self._rest_hp[1] > 75.0:
                self._resting = False
                self._rest_denied_until = now + 300.0
                self.say("laff is not rising here - carrying on")
                return None
            self._status = "resting in the playground (laff %d/%d)" % (hp, mx)
            self._plan_note = self._status
            return None
        zone = w.hood_zone()
        goal = self._route_to_zone(zone, fresh=True) if zone else None
        if goal is None:
            self._status = "laff low (%d/%d): looking for a playground" % (hp, mx)
            self._plan_note = self._status
        return goal

    # ---- auto fishing ----
    def toggle_auto_fish(self):
        self.auto_fish = not self.auto_fish
        self.goal = None
        self._release()
        if not self.auto_fish:
            spot = self.world.active_fishing_spot() if hasattr(self.world, "active_fishing_spot") else None
            if spot is not None:
                self.world.leave_fishing(spot)
        self.say("auto fishing %s" % ("on (tasks and grinding wait while it is)" if self.auto_fish else "off"))

    def _catch_watch(self):
        """Say so whenever something new lands in the bucket."""
        w = self.world
        if not hasattr(w, "fish_tank"):
            return
        count, cap = w.fish_tank()
        if self._tank_seen is not None and count > self._tank_seen:
            self.stats["fish_caught"] += count - self._tank_seen
            what = w.last_fish() if hasattr(w, "last_fish") else "a fish"
            self.say("caught %s! bucket %d/%d%s" % (what, count, cap, " - full" if count >= cap else ""))
        self._tank_seen = count

    def _bucket_full(self):
        if not hasattr(self.world, "fish_tank"):
            return False
        count, cap = self.world.fish_tank()
        return count >= cap > 0

    def _sell_goal(self):
        """Run to the Fisherman (in the hood's playground)."""
        w = self.world
        npc = w.fisherman()
        if npc is not None:
            return ("fisherman", npc)
        if not w.in_playground():
            zone = w.hood_zone()
            route = self._route_to_zone(zone, fresh=True) if zone else None
            if route is not None:
                self._status = "heading to the playground to sell"
                return route
        self._status = "waiting for a Fisherman"
        return None

    def _fishing_tick(self):
        """What happens while standing still: casting on a pier, or selling. None means the toon needs to walk somewhere."""
        w = self.world
        count, cap = w.fish_tank()
        if self._selling and count == 0:
            self.stats["fish_sold"] += self._selling
            self.say("sold %d fish (%d jellybeans now)" % (self._selling, w.jellybeans()))
            self._selling = 0
        if w.sell_fish():
            self._selling = count
            return "selling %d fish to the Fisherman" % count
        spot = w.active_fishing_spot()
        if spot is not None:
            out = hasattr(w, "line_out") and w.line_out(spot)
            if (count >= cap or w.jellybeans() < w.cast_cost()) and not out:
                self.say("bucket full (%d/%d) -> off to sell" % (count, cap) if count >= cap else "out of jellybeans -> leaving the pier")
                w.leave_fishing(spot)
                return "leaving the pier"
            status = w.cast_tick(spot)
            if status != self._fish_status:
                self._fish_status = status
                if status.startswith("Casting"):
                    self.stats["casts"] += 1
                self.vlog("fish", "%s (bucket %d/%d, %d jellybeans)" % (status, count, cap, w.jellybeans()))
            return status
        if w.fishing_entry_pending():
            return "stepping onto the pier"
        return None

    def _fishing_goal(self):
        """Fisherman when the bucket is full (or the beans ran out with fish aboard), otherwise a free pier."""
        w = self.world
        count, cap = w.fish_tank()
        broke = w.jellybeans() < w.cast_cost()
        if count >= cap or (broke and count > 0):
            return self._sell_goal()
        elif broke:
            self.auto_fish = False
            self.pause("out of jellybeans (%d, a cast costs %d) and no fish to sell" % (w.jellybeans(), w.cast_cost()))
            return None
        else:
            spot = w.nearest_fishing_spot(None)
            if spot is not None:
                return ("fishspot", spot)
            what = "a free pier"
        if not w.in_playground():
            zone = w.hood_zone()
            route = self._route_to_zone(zone, fresh=True) if zone else None
            if route is not None:
                self._status = "heading to the playground for " + what
                return route
        self._status = "waiting for " + what
        return None

    def _idle_reason(self):
        if self._plan_note:
            return self._plan_note
        if not (self.auto_quests or self.auto_cog_grind):
            return "idle: turn on AUTO TASKS or COG GRIND in the bot menu"
        if self.auto_quests and self.selected_quest_id is not None:
            return "idle: task %s cannot be advanced right now" % self.selected_quest_id
        if self.auto_quests:
            return "idle: no task to work on (waiting for new tasks)"
        return "idle: nothing to grind"

    def _avoid_zones(self):
        """Trigger zones to keep out of, minus the one the bot is deliberately heading for. Refreshed about once a second."""
        w, now = self.world, self.clock()
        if not hasattr(w, "trigger_zones"):
            return ()
        if now - self._zones_at > 1.0:
            self._zones_at = now
            try:
                self._zones = w.trigger_zones()
            except Exception:
                self._zones = []
        mine = self._goal_trigger_key()
        return [(x, y, r) for x, y, r, key in self._zones if key != mine]

    def _goal_trigger_key(self):
        g = self.goal
        if not g:
            return None
        if g[0] in ("building", "trolley"):
            return (g[0], id(g[1]))
        if g[0] == "tunnel":
            return ("tunnel", g[2])
        if g[0] == "npc":
            return ("npc", g[1])
        if g[0] == "fisherman":
            return ("npc", getattr(g[1], "npcId", None))
        return None

    def _safe_point(self, x, y):
        """Move a point out of any trigger zone it lies in (a street's visibility group can be centred on a door or a tunnel mouth)."""
        for zx, zy, r, _ in self._zones:
            d = ((x - zx) ** 2 + (y - zy) ** 2) ** 0.5
            if d < r + 2.0:
                k = (r + 4.0) / max(d, 0.1)
                x, y = zx + (x - zx) * k, zy + (y - zy) * k
        return x, y

    def _arrive_radius(self):
        """How close counts as 'there'. Solid things (NPCs, doors, Cogs, the trolley) keep the toon a little short of their centre."""
        return {"npc": 3.0, "building": 2.8, "trolley": 3.5, "fishspot": 2.5, "tunnel": 3.0, "object": 1.2, "treasure": 1.2, "point": 1.5, "explore": 9.0, "fisherman": 3.0}.get(self.goal[0] if self.goal else "", 2.0)

    def _arrive(self):
        self._release()
        arrived_goal = self.goal
        self._release()
        arrived_goal = self.goal
        if arrived_goal and arrived_goal[0] == "npc":
            if self.world.interact_npc(arrived_goal[1]):
                self.say("interacting with NPC %s" % arrived_goal[1])
                self._status = "NPC interaction"
            else:
                self.say("NPC %s is not ready to interact" % arrived_goal[1])
                self._status = "waiting for NPC"
        elif arrived_goal and arrived_goal[0] == "building":
            if self.world.enter_building(arrived_goal[1]):
                self._expect_until = self.clock() + 12.0
                self.say("entering matching building")
                self._status = "entering building"
            else:
                self.say("building door is not ready")
                self._status = "waiting for building door"
        elif arrived_goal and arrived_goal[0] == "fisherman":
            if self.world.talk_fisherman(arrived_goal[1]):
                self._expect_until = self.clock() + 12.0
                self.say("talking to the Fisherman")
                self._status = "talking to the Fisherman"
            else:
                self.say("the Fisherman is not ready: %s" % getattr(self.world, "last_error", ""))
        elif arrived_goal and arrived_goal[0] == "explore":
            zone, ident = arrived_goal[2]
            self._explored.setdefault(zone, set()).add(ident)
            self.vlog("search", "reached %s in %s; scanning" % (ident, self.map.names.get(zone, zone)))
            self._scan_at = -99.0
        elif arrived_goal and arrived_goal[0] == "treasure":
            self.world.grab_treasure(arrived_goal[1])
            self.stats["treasures"] += 1
            self.say("collected a treasure")
        elif arrived_goal and arrived_goal[0] == "trolley":
            if self.world.board_trolley(arrived_goal[1]):
                self.say("boarding the trolley")
                self._status = "boarding the trolley"
                self._wait.reset()
            else:
                self.say("trolley is not ready")
                self._status = "waiting for the trolley"
        elif arrived_goal and arrived_goal[0] == "fishspot":
            if self.world.enter_fishing(arrived_goal[1]):
                self.say("entering fishing spot")
                self._status = "entering fishing spot"
            else:
                self.say("fishing spot is not ready")
                self._status = "waiting for fishing spot"
        elif arrived_goal and arrived_goal[0] == "tunnel":
            if self.world.enter_tunnel(arrived_goal[2]):
                self._expect_until = self.clock() + 12.0
                self.stats["tunnels"] += 1
                self.say("using tunnel toward zone %s" % arrived_goal[3])
                self._status = "changing zone"
            else:
                self.say("tunnel is not ready: %s" % (getattr(self.world, "last_error", "") or "not in the walking state"))
                self._status = "waiting for tunnel"
        else:
            self.say("arrived (%s)" % (arrived_goal,))
            self._status = "arrived"
        self.goal = None
        self._nav.reset(keep_map=True)

    def _goal_key(self, goal):
        kind = goal[0]
        if kind in ("object", "building", "trolley", "fishspot", "treasure", "fisherman"):
            return (kind, id(goal[1]))
        if kind == "npc":
            return ("npc", goal[1])
        if kind == "tunnel":
            return ("tunnel", goal[3] if len(goal) > 3 else None)
        return (kind,) + tuple(goal[1:])

    def _is_ignored(self, key):
        return self._ignored.get(key, 0.0) > self.clock()

    def _prune_ignored(self):
        now = self.clock()
        for k in [k for k, t in self._ignored.items() if t <= now]:
            del self._ignored[k]

    def _ignored_ids(self):
        return frozenset(k[1] for k in self._ignored if k[0] in ("object", "building", "trolley", "fishspot", "treasure", "fisherman"))

    def _abandon(self, reason):
        now = self.clock()
        goal = self.goal
        if goal is not None:
            self._ignored[self._goal_key(goal)] = now + 120.0
        self.stats["giveups"] += 1
        self.say("giving up on %s: %s" % (goal[0] if goal else "goal", reason))
        self._abandons = [t for t in self._abandons if now - t < 240.0] + [now]
        self.goal = None
        self._release()
        self._nav.reset(keep_map=True)
        if len(self._abandons) >= 4:
            self.pause("could not reach 4 targets in a row (%s) - please take over" % reason)

    ENGAGE_WAIT = 8.0

    def _wait_for_cog(self):
        """Next to the Cog: stand and let the battle start. Keep the goal, so it follows if the Cog walks on."""
        self._release()
        now = self.clock()
        if self._engage_since is None:
            self._engage_since = now
            self.say("next to the Cog; waiting for the battle")
        self._status = "waiting for the Cog to engage"
        if now - self._engage_since > self.ENGAGE_WAIT:
            self._engage_since = None
            self._abandon("it never started a battle")

    def _walk(self, target):
        w, now = self.world, self.clock()
        radius = self._arrive_radius()
        rx, ry = w.rel(*target)
        dist = math.hypot(rx, ry)
        kind = self.goal[0]
        if kind != "object" or dist > 4.0:
            self._engage_since = None
        if dist <= radius:
            if kind == "object":
                self._wait_for_cog()
            else:
                self._arrive()
            return
        # probe and decide ~10 times a second (the game runs Python in a browser); hold the last decision in between
        if self._nav_act is None or now - self._nav_t >= 0.1:
            probe = getattr(w, "probe_free", None)
            free = probe(nav.OFFSETS, nav.LOOK) if probe else None
            act = self._nav.decide((target[0], target[1]), w.pos(), w.heading(), free, goal_radius=radius, avoid=self._avoid_zones())
            self._nav_t, self._nav_act = now, act
            if act.status != self._last_nav_status:
                self._last_nav_status = act.status
                self.vlog("nav", "%s at %.0f,%.0f toward %s, %.0fm to go" % (act.status or "walking", w.pos()[0], w.pos()[1], self.goal[0], dist))
            if act.event:
                self.say("nav: %s at %.0f,%.0f (%s)" % (act.event, w.pos()[0], w.pos()[1], self.goal[0]))
            if act.give_up:
                if kind == "object" and dist <= 8.0:
                    self._wait_for_cog()
                elif dist <= radius * 2.5:
                    self._arrive()           # solid NPCs/doors can stop the toon a little short; try the interaction from here
                else:
                    self._abandon(act.event or "unreachable")
                return
        act = self._nav_act
        left, right, fwd, rev = self._steer.apply(act)
        self._nav.note_motion(fwd or rev, w.pos())
        self._hold("turnLeft", left)
        self._hold("turnRight", right)
        self._hold("forward", fwd)
        self._hold("reverse", rev)
        self._status = "%s %.0fm" % (act.status or "walking", dist)

    # ---- gag preferences (saved) ----
    def _save_prefs(self):
        if self.store:
            self.store.save("gag_prefs", self.gag_prefs.to_dict())

    def _prefs_changed(self, **changes):
        d = self.gag_prefs.to_dict()
        d.update(changes)
        self.gag_prefs = gagpick.GagPrefs.from_dict(d)
        self._save_prefs()

    def set_gag_mode(self, mode):
        self._prefs_changed(mode=mode)
        self.say("gag strategy: %s" % self.gag_prefs.mode)

    def toggle_gag_track(self, track):
        enabled = set(self.gag_prefs.enabled)
        enabled.symmetric_difference_update({track})
        if not enabled:
            enabled = {track}              # never switch every attack track off
        self._prefs_changed(enabled=sorted(enabled))
        self.say("%s gags %s" % (self.world.gag_track_name(track) if hasattr(self.world, "gag_track_name") else track,
                                 "on" if track in self.gag_prefs.enabled else "off"))

    def set_train_track(self, track):
        """Pick the track to build (and switch to training), or None to stop and go back to the strategy used before."""
        if track is not None:
            if self.gag_prefs.mode != "train":
                self._mode_before_train = self.gag_prefs.mode
            self._prefs_changed(train=track, mode="train")
        else:
            back = getattr(self, "_mode_before_train", "efficient")
            self._prefs_changed(train=None, mode=back if back != "train" else "efficient")
        self.say("training: %s" % ("nothing" if track is None else (self.world.gag_track_name(track) if hasattr(self.world, "gag_track_name") else track)))

    def toggle_reserve_uber(self):
        self._prefs_changed(reserve_uber=not self.gag_prefs.reserve_uber)
        self.say("top-level gags %s" % ("kept in reserve" if self.gag_prefs.reserve_uber else "used freely"))

    def move_track_first(self, track):
        order = [track] + [t for t in self.gag_prefs.order if t != track]
        self._prefs_changed(order=order)
        self.say("track priority: %s first" % (self.world.gag_track_name(track) if hasattr(self.world, "gag_track_name") else track))

    def _choose_gag(self):
        """-> ((track, level) | None, reason, target index | None). Uses the game's real damage numbers; falls back to the old picker
        only if the stats could not be read."""
        w = self.world
        stats = w.gag_stats() if hasattr(w, "gag_stats") else []
        if stats:
            name = w.gag_name if hasattr(w, "gag_name") else (lambda t, l: "track %d level %d" % (t, l))
            ch = gagpick.choose(w.battle_cogs(), stats, self.gag_prefs, name)
            if ch is not None:
                return (ch.track, ch.level), ch.reason, ch.target
            if any(g.count > 0 for g in stats):
                return None, "", None
        pick = battle_choice.pick_attack(w.num_item)
        return pick, ("gag stats unavailable, used the basic picker" if hasattr(w, "gag_stats") else ""), None

    # ---- battle ----
    def _battle_tick(self):
        w = self.world
        tb, st = w.town_battle(), w.battle_state()
        if tb is None or st is None or st == self._battle_seen or self.clock() < self._battle_retry_at:
            return
        try:
            if st == "Attack":
                hp, mx = w.hp()
                if mx and hp / float(mx) < self.low_hp_frac:
                    self.say("low hp - running")
                    getattr(tb, "_TownBattle__handleAttackPanelDone")({"mode": "Run"})
                    self._battle_seen = st
                    return
                pick, reason, self._pending_target = self._choose_gag()
                if pick is None:
                    self.say("no gags - passing")
                    getattr(tb, "_TownBattle__handleAttackPanelDone")({"mode": "Pass"})
                    self._battle_seen = st
                    return
                name = w.gag_name(pick[0], pick[1]) if hasattr(w, "gag_name") else "track %d level %d" % pick
                self.stats["attacks"] += 1
                self.say("attack with %s%s" % (name, (": " + reason) if reason else ""))
                getattr(tb, "_TownBattle__handleAttackPanelDone")({"mode": "Inventory", "track": pick[0], "level": pick[1]})
            elif st == "ChooseCog":
                idx = self._pending_target if self._pending_target is not None else (battle_choice.pick_target(w.battle_cogs()) or 0)
                self._pending_target = None
                getattr(tb, "_TownBattle__handleChooseCogPanelDone")({"mode": "Avatar", "avatar": idx})
            elif st == "Run":
                getattr(tb, "_TownBattle__handleRunPanelDone")(1)  # DGG.DIALOG_OK
            self._battle_seen = st
        except Exception as e:
            self._battle_retry_at = self.clock() + 0.5      # try again shortly instead of hammering the handler every frame
            self.say("battle step failed: %r" % (e,))
