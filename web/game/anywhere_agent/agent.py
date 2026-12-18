"""The bot brain: one tick per frame. Starts PAUSED; F8 / the BOT button toggles; any human input pauses it at once."""
import math
import time
from collections import deque

from anywhere_agent import activities, battle_choice, gags, nav, quest_view, turnin
from anywhere_agent.stuck import StuckDetector
from anywhere_agent.takeover import HumanGuard

CTRL = ("forward", "turnLeft", "turnRight")


class Agent:
    def __init__(self, world, hud=None, clock=time.monotonic, low_hp_frac=0.3, log=None):
        self.world, self.hud, self.clock = world, hud, clock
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
        if state == "battle":
            self._release()
            if self.auto_battle:
                self._battle_tick()
                self._status = "BATTLE (AUTO)"
            else:
                self._status = "BATTLE (MANUAL)"
            return self._draw(None)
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
        if state not in ("walk", "swim"):
            # loading screens, minigames, the trolley, shops, dialogs: nothing to steer, so hold no controls and wait
            self._release()
            self._status = "busy: %s" % (state or "loading")
            self._wait.tick()
            if self._wait.expired():
                self.pause("stuck waiting in state %r for over %d minutes - please take over" % (state, self._wait.limit // 60))
            return self._draw(None)
        self._wait.reset()
        if w.in_toon_interior():
            if self._interior_since is None:
                self._interior_since = self.clock()
        else:
            self._interior_since = None
        self._prune_ignored()
        w.exclude_ids = self._ignored_ids()
        if self.goal is None and (self.auto_quests or self.auto_cog_grind):
            self._status = ""
            self._plan_note = ""
            self.goal = self._quest_goal()
            self._plan_note = self._plan_note or self._status
        if self.goal != self._nav_goal:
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
                elif self.clock() - self._lost_since > (1.5 if self.goal[0] in ("object", "trolley", "fishspot") else 6.0):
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
        route = self._route_to_zone(None)
        if route is not None:
            self._status = "roaming to find a trolley"
            return route
        self._status = "waiting for a trolley (go to a playground)"
        return None

    def _entry_goal(self, entry):
        """The next goal for one active task, or None (with a status or a recorded reason) when it cannot be advanced now."""
        w = self.world
        if w.complete(entry) and entry.to_npc is not None:
            goal = self._go_to_turnin(entry.to_npc)
            if goal is not None:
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
            route = self._route_to_zone(quest.getLocation())
            if route is not None:
                return route
            self._status = "waiting for matching building in this street"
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
            route = self._route_to_zone(quest.getLocation())
            if route is not None:
                return route
            self._status = "waiting for matching Cog in this street"
            return None
        if kind == "RecoverItemQuest":
            try:
                from toontown.quest import Quests
                if quest.getHolder() == Quests.AnyFish:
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
                route = self._route_to_zone(quest.getLocation())
                if route is not None:
                    return route
                self._status = "waiting for matching recovery Cogs"
            except Exception:
                self._status = "recovery task adapter unavailable"
            return None
        self._block(entry.quest_id, "task type not automated: " + kind)
        return None

    def _interior_exit(self):
        w = self.world
        if not w.in_toon_interior():
            return None
        if self._interior_since is None or self.clock() - self._interior_since < 4.0:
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
            route = self._route_to_zone(None)
            if route is not None:
                self._status = "roaming to find Cogs"
                return route
            self._status = "waiting for a live Cog in this area"
        return self._interior_exit()

    def _target_pos(self):
        g = self.goal
        if g is None:
            return None
        if g[0] == "point":
            return (g[1], g[2], g[3])
        if g[0] in ("object", "trolley"):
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

    def _arrive_radius(self):
        """How close counts as 'there'. Solid things (NPCs, doors, Cogs, the trolley) keep the toon a little short of their centre."""
        return {"npc": 3.0, "building": 2.8, "trolley": 3.5, "fishspot": 2.5, "tunnel": 3.0, "object": 3.0, "point": 1.5}.get(self.goal[0] if self.goal else "", 2.0)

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
                self.say("entering matching building")
                self._status = "entering building"
            else:
                self.say("building door is not ready")
                self._status = "waiting for building door"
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
        if kind in ("object", "building", "trolley", "fishspot"):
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
        return frozenset(k[1] for k in self._ignored if k[0] in ("object", "building", "trolley", "fishspot"))

    def _abandon(self, reason):
        now = self.clock()
        goal = self.goal
        if goal is not None:
            self._ignored[self._goal_key(goal)] = now + 120.0
        self.say("giving up on %s: %s" % (goal[0] if goal else "goal", reason))
        self._abandons = [t for t in self._abandons if now - t < 240.0] + [now]
        self.goal = None
        self._release()
        self._nav.reset(keep_map=True)
        if len(self._abandons) >= 4:
            self.pause("could not reach 4 targets in a row (%s) - please take over" % reason)

    def _walk(self, target):
        w, now = self.world, self.clock()
        radius = self._arrive_radius()
        rx, ry = w.rel(*target)
        dist = math.hypot(rx, ry)
        if dist <= radius:
            self._arrive()
            return
        # probe and decide ~10 times a second (the game runs Python in a browser); hold the last decision in between
        if self._nav_act is None or now - self._nav_t >= 0.1:
            probe = getattr(w, "probe_free", None)
            free = probe(nav.OFFSETS, nav.LOOK) if probe else None
            act = self._nav.decide((target[0], target[1]), w.pos(), w.heading(), free, goal_radius=radius)
            self._nav_t, self._nav_act = now, act
            if act.event:
                self.say("nav: %s at %.0f,%.0f (%s)" % (act.event, w.pos()[0], w.pos()[1], self.goal[0]))
            if act.give_up:
                if dist <= radius * 2.5:
                    self._arrive()           # solid NPCs/doors can stop the toon a little short; try the interaction from here
                else:
                    self._abandon(act.event or "unreachable")
                return
        act = self._nav_act
        self._hold("turnLeft", act.left)
        self._hold("turnRight", act.right)
        self._hold("forward", act.forward)
        self._hold("reverse", act.reverse)
        self._status = "%s %.0fm" % (act.status or "walking", dist)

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
                pick = battle_choice.pick_attack(w.num_item)
                if pick is None:
                    self.say("no gags - passing")
                    getattr(tb, "_TownBattle__handleAttackPanelDone")({"mode": "Pass"})
                    self._battle_seen = st
                    return
                self.say("attack track %d level %d" % pick)
                getattr(tb, "_TownBattle__handleAttackPanelDone")({"mode": "Inventory", "track": pick[0], "level": pick[1]})
            elif st == "ChooseCog":
                idx = battle_choice.pick_target(w.battle_cogs()) or 0
                getattr(tb, "_TownBattle__handleChooseCogPanelDone")({"mode": "Avatar", "avatar": idx})
            elif st == "Run":
                getattr(tb, "_TownBattle__handleRunPanelDone")(1)  # DGG.DIALOG_OK
            self._battle_seen = st
        except Exception as e:
            self._battle_retry_at = self.clock() + 0.5      # try again shortly instead of hammering the handler every frame
            self.say("battle step failed: %r" % (e,))
