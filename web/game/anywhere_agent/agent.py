"""The bot brain: one tick per frame. Starts PAUSED; F8 / the BOT button toggles; any human input pauses it at once."""
import time
from collections import deque

from anywhere_agent import battle_choice, geometry, quest_view
from anywhere_agent.stuck import StuckDetector
from anywhere_agent.takeover import HumanGuard

CTRL = ("forward", "turnLeft", "turnRight")


class Agent:
    def __init__(self, world, hud=None, clock=time.monotonic, low_hp_frac=0.3):
        self.world, self.hud, self.clock = world, hud, clock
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
        self._status = ""
        self._manual_guard_after = 0.0

    # ---- control surface ----
    def say(self, msg):
        self.log.append(msg)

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
        return "Bot: %s | Tasks: %s | Battles: %s | Cog grind: %s\n%s" % (
            "PAUSED" if self.paused else "RUNNING",
            "ON" if self.auto_quests else "OFF",
            "ON" if self.auto_battle else "OFF",
            "ON" if self.auto_cog_grind else "OFF",
            self.log[-1] if self.log else "No recent activity")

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
            self.pause("human input (F8 to resume)")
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
        if self.auto_quests:
            npc_status = w.npc_interaction_tick(self.selected_quest_id)
            if npc_status:
                self._status = npc_status
                return self._draw(None)
            fish_task = self._fish_task()
            if fish_task and (w.active_fishing_spot() is not None or w.fishing_entry_pending()):
                self._status = w.fish_task_tick(*fish_task)
                return self._draw(None)
        if self.goal is None and (self.auto_quests or self.auto_cog_grind):
            self.goal = self._quest_goal()
        target = self._target_pos()
        if target is None:
            self._release()
            self._status = "idle (no goal)" if self.goal is None else "waiting: target not loaded"
            return self._draw(None)
        self._walk(target)
        return self._draw(target)

    def _draw(self, target):
        hp, mx = self.world.hp() if self.world.ready() else (0, 0)
        status = "%s | hp %s/%s | goal %s" % (self._status, hp, mx, self.goal)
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

    def _route_to_zone(self, zone_id):
        current = self.world.current_canonical_zone()
        if current is not None:
            self._visited_zones.add(current)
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

    def _quest_goal(self):
        if self.world.in_dynamic_zone():
            self._status = "inside an interior; waiting for the current activity to finish"
            return None
        entries = quest_view.parse(self.world.raw_quests()) if self.auto_quests else []
        if self.selected_quest_id is not None and self.auto_quests:
            entries = [entry for entry in entries if entry.quest_id == self.selected_quest_id]
            if not entries:
                self.selected_quest_id = None
                self.say("Selected task is no longer active; returning to automatic task order")
                entries = quest_view.parse(self.world.raw_quests())
        for entry in entries:
            if self.world.complete(entry) and entry.to_npc is not None:
                if self.world.npc(entry.to_npc) is not None:
                    self.say("task complete -> return to NPC %s" % entry.to_npc)
                    return ("npc", entry.to_npc)
                npc_zone = self.world.npc_zone(entry.to_npc)
                route = self._route_to_zone(npc_zone) if npc_zone is not None else None
                if route is not None:
                    self.say("task complete -> travel to turn-in NPC")
                    return route
                self._status = "waiting for task turn-in NPC"
                continue
            quest = self.world.quest(entry.quest_id)
            if quest is None:
                continue
            kind = quest.__class__.__name__
            if kind in ("VisitQuest", "DeliverItemQuest"):
                if entry.to_npc is not None:
                    if self.world.npc(entry.to_npc) is not None:
                        self.say("%s -> NPC %s" % (kind, entry.to_npc))
                        return ("npc", entry.to_npc)
                    npc_zone = self.world.npc_zone(entry.to_npc)
                    route = self._route_to_zone(npc_zone) if npc_zone is not None else None
                    if route is not None:
                        return route
                    self._status = "waiting for target NPC zone or NPC load"
            elif kind in ("BuildingQuest", "BuildingNewbieQuest"):
                door = self.world.nearest_building_door(quest)
                if door is not None:
                    self.say("building task -> matching building")
                    return ("building", door)
                route = self._route_to_zone(quest.getLocation())
                if route is not None:
                    return route
                self._status = "waiting for matching building in this street"
            else:
                try:
                    from toontown.quest import Quests
                    is_cog_task = isinstance(quest, Quests.CogQuest)
                except Exception:
                    is_cog_task = kind.startswith(("Cog", "Skelecog"))
                special = ("VPQuest", "VPNewbieQuest", "CFOQuest", "CFONewbieQuest", "SupervisorQuest", "SupervisorNewbieQuest", "ForemanQuest", "ForemanNewbieQuest")
                if is_cog_task and kind in special:
                    self._status = "boss objective needs a boss-specific adapter: " + kind
                elif is_cog_task:
                    target = self.world.nearest_cog(quest)
                    if target is not None:
                        self.say("task target -> matching Cog")
                        return ("object", target)
                    route = self._route_to_zone(quest.getLocation())
                    if route is not None:
                        return route
                    self._status = "waiting for matching Cog in this street"
                elif kind == "RecoverItemQuest":
                    try:
                        from toontown.quest import Quests
                        if quest.getHolder() == Quests.AnyFish:
                            spot = self.world.nearest_fishing_spot(quest)
                            if spot is not None:
                                self.say("recovery task -> fishing spot")
                                return ("fishspot", spot)
                            route = self._route_to_zone(quest.getLocation())
                            if route is not None:
                                return route
                            self._status = "waiting for a fishing spot in this area"
                        else:
                            target = self.world.nearest_recovery_cog(quest)
                            if target is not None:
                                self.say("recovery task -> matching Cog")
                                return ("object", target)
                            route = self._route_to_zone(quest.getLocation())
                            if route is not None:
                                return route
                            self._status = "waiting for matching recovery Cogs"
                    except Exception:
                        self._status = "recovery task adapter unavailable"
                elif kind == "TrackChoiceQuest":
                    # TrackChoiceQuest is completed through the NPC track-choice GUI.
                    # Route to its target NPC; npc_interaction_tick() selects a track
                    # through the normal client callback once the choice page appears.
                    npc_id = entry.to_npc
                    if npc_id is not None and self.world.npc(npc_id) is not None:
                        self.say("track-choice task -> NPC %s" % npc_id)
                        return ("npc", npc_id)
                    npc_zone = self.world.npc_zone(npc_id) if npc_id is not None else None
                    route = self._route_to_zone(npc_zone) if npc_zone is not None else None
                    if route is not None:
                        self.say("track-choice task -> travel to NPC")
                        return route
                    self._status = "waiting for track-choice NPC"
                elif kind == "DeliverGagQuest":
                    self._status = "gag-delivery task needs a dedicated inventory and delivery adapter"
                else:
                    self._status = "task type needs a dedicated adapter: " + kind
        if self.auto_cog_grind:
            target = self.world.nearest_cog(None)
            if target is not None:
                self.say("Cog grind -> nearest live Cog")
                return ("object", target)
            route = self._route_to_zone(None)
            if route is not None:
                self._status = "roaming to find Cogs"
                return route
            self._status = "waiting for a live Cog in this area"
        return None

    def _target_pos(self):
        g = self.goal
        if g is None:
            return None
        if g[0] == "point":
            return (g[1], g[2], g[3])
        if g[0] == "object":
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

    def _walk(self, target):
        w, now = self.world, self.clock()
        rx, ry = w.rel(*target)
        s = geometry.steer(rx, ry)
        if s["arrived"]:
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
                    self.say("tunnel is not ready")
                    self._status = "waiting for tunnel"
            else:
                self.say("arrived (%s)" % (arrived_goal,))
                self._status = "arrived"
            self.goal = None
            return
        if now < self._recover_until:
            self._hold("forward", True)
            self._hold("turnRight", True)
            self._hold("turnLeft", False)
            self._status = "unsticking"
            return
        self._hold("turnLeft", s["left"])
        self._hold("turnRight", s["right"])
        self._hold("forward", s["forward"])
        self._status = "walking %.0fm" % s["dist"]
        if self.stuck.update(w.pos(), s["forward"]):
            self._recoveries += 1
            self.stuck.reset()
            self._recover_until = now + 0.8
            self.say("stuck, recovery %d" % self._recoveries)
            if self._recoveries >= 4:
                self.pause("stuck near %.0f,%.0f - please take over" % w.pos()[:2])

    # ---- battle ----
    def _battle_tick(self):
        w = self.world
        tb, st = w.town_battle(), w.battle_state()
        if tb is None or st is None or st == self._battle_seen:
            return
        self._battle_seen = st
        try:
            if st == "Attack":
                hp, mx = w.hp()
                if mx and hp / float(mx) < self.low_hp_frac:
                    self.say("low hp - running")
                    getattr(tb, "_TownBattle__handleAttackPanelDone")({"mode": "Run"})
                    return
                pick = battle_choice.pick_attack(w.num_item)
                if pick is None:
                    self.say("no gags - passing")
                    getattr(tb, "_TownBattle__handleAttackPanelDone")({"mode": "Pass"})
                    return
                self.say("attack track %d level %d" % pick)
                getattr(tb, "_TownBattle__handleAttackPanelDone")({"mode": "Inventory", "track": pick[0], "level": pick[1]})
            elif st == "ChooseCog":
                idx = battle_choice.pick_target(w.battle_cogs()) or 0
                getattr(tb, "_TownBattle__handleChooseCogPanelDone")({"mode": "Avatar", "avatar": idx})
            elif st == "Run":
                getattr(tb, "_TownBattle__handleRunPanelDone")(1)  # DGG.DIALOG_OK
        except Exception as e:
            self.say("battle step failed: %r" % (e,))
