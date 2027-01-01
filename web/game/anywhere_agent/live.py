"""Adapter onto the running Open Toontown client. Best-effort everywhere: a missing attribute returns a default
and never raises into the game loop. Panda3D / game imports are lazy so the pure modules stay testable."""
import builtins
import math
import time

BOT_SRC = "anywhere-agent"


def _input_state():
    """The game's global InputState instance (imported lazily: a fresh import at startup trips a circular import in the web build)."""
    st = getattr(builtins, "inputState", None)
    if st is not None:
        return st
    from direct.showbase.InputStateGlobal import inputState
    return inputState


def branch_zone(zone):
    """A street's visibility sections (1105, 1122 ...) all belong to its branch (1100). Playgrounds (x000) and interiors (500 up) stay."""
    return zone - zone % 100 if zone % 1000 < 500 else zone


def _canon(zone_util, zone):
    return branch_zone(zone_util.getCanonicalZoneId(zone))


def _g(obj, name, default=None):
    try:
        return getattr(obj, name)
    except Exception:
        return default


class World:
    exclude_ids = frozenset()   # id() of targets the agent has given up on for now (set by the agent before it asks for a target)
    ignore_mouse = False        # true while the bot menu is open: taps on its buttons must not count as "a human grabbed the controls"
    _probe_state = None
    _probe_failed = False
    last_error = ""
    last_human = ""            # what the last physical_down() hit, for the "PAUSED: human input" message

    def _pick(self, choices):
        """Nearest (distance, object) pair that is not on the agent's ignore list."""
        live = [c for c in choices if id(c[1]) not in self.exclude_ids]
        return min(live, key=lambda pair: pair[0])[1] if live else None

    def heading(self):
        return float(self.av.getH(builtins.render))

    def in_playground(self):
        """True in a hood's playground (safe zone), where toons recover laff points."""
        try:
            return "Playground" in type(self.place()).__name__
        except Exception:
            return False

    def hood_zone(self):
        """The hood id of the area the toon is in (its playground is where the bot goes to rest)."""
        try:
            from toontown.hood import ZoneUtil
            return ZoneUtil.getCanonicalHoodId(self.place().getZoneId())
        except Exception:
            return None

    def probe_free(self, offsets, look):
        """How far the toon can walk before hitting a wall, for each heading offset (degrees, +left); None when probing is unavailable.
        Casts short collision segments (body width: centre plus both sides for the forward arc) against the game's wall mask."""
        if self._probe_failed:
            return None
        try:
            from panda3d.core import BitMask32, CollisionHandlerQueue, CollisionNode, CollisionSegment, CollisionTraverser, Point3
            try:
                from otp.otpbase import OTPGlobals
                wall = OTPGlobals.WallBitmask
            except Exception:
                wall = BitMask32(1)
            st = World._probe_state
            if st is None:
                trav, queue, node = CollisionTraverser("ttbot-probe"), CollisionHandlerQueue(), CollisionNode("ttbot-probe")
                node.setFromCollideMask(wall)
                node.setIntoCollideMask(BitMask32.allOff())
                segs = []
                for off in offsets:
                    for lat in ((0.0, 0.6, -0.6) if -65 <= off <= 65 else (0.0,)):
                        seg = CollisionSegment()
                        node.addSolid(seg)
                        segs.append((off, lat, seg))
                np_ = builtins.render.attachNewNode(node)
                trav.addCollider(np_, queue)
                st = World._probe_state = (trav, queue, np_, segs)
            trav, queue, _np, segs = st
            import math as _m
            ax, ay, az = self.pos()
            h = self.heading()
            keys = {}
            for off, lat, seg in segs:
                a = _m.radians(h + off)
                dx, dy = -_m.sin(a), _m.cos(a)
                sx, sy = ax - dy * lat, ay + dx * lat
                seg.setPointA(Point3(sx, sy, az + 1.0))
                seg.setPointB(Point3(sx + dx * look, sy + dy * look, az + 1.0))
                keys[(round(sx, 3), round(sy, 3), round(sx + dx * look, 3), round(sy + dy * look, 3))] = (off, lat, sx, sy)
            trav.traverse(builtins.render)
            free = {off: look for off in offsets}
            for e in queue.getEntries():
                fr = e.getFrom()
                a, b = fr.getPointA(), fr.getPointB()
                hit = keys.get((round(a[0], 3), round(a[1], 3), round(b[0], 3), round(b[1], 3)))
                if hit is None:
                    continue
                off, lat, sx, sy = hit
                p = e.getSurfacePoint(builtins.render)
                d = _m.hypot(p[0] - sx, p[1] - sy)
                if d < 0.5:
                    continue        # the ray starts inside this solid (the pier's own barrier): turning cannot avoid it
                if d < free[off]:
                    free[off] = d
            return [free[o] for o in offsets]
        except Exception:
            World._probe_failed = True
            return None

    @property
    def av(self):
        return getattr(builtins, "localAvatar", None)

    def ready(self):
        return self.av is not None and getattr(builtins, "base", None) is not None and _g(builtins.base, "cr") is not None

    # ---- self ----
    def pos(self):
        p = self.av.getPos(builtins.render)
        return (p[0], p[1], p[2])

    def rel(self, x, y, z):
        from panda3d.core import Point3
        p = self.av.getRelativePoint(builtins.render, Point3(x, y, z))
        return p[0], p[1]

    def hp(self):
        return _g(self.av, "hp", 0) or 0, _g(self.av, "maxHp", 1) or 1

    def raw_quests(self):
        return _g(self.av, "quests", []) or []

    def quest(self, quest_id):
        try:
            from toontown.quest import Quests
            return Quests.getQuest(quest_id)
        except Exception:
            return None

    def quest_lines(self):
        from anywhere_agent.quest_view import parse
        lines = []
        for entry in parse(self.raw_quests()):
            q = self.quest(entry.quest_id)
            if q is None:
                lines.append("Task %s: details unavailable" % entry.quest_id)
                continue
            try:
                title = q.getString()
            except Exception:
                title = q.__class__.__name__
            try:
                progress = q.getProgressString(self.av, list(entry))
                if progress:
                    title += " - " + progress
            except Exception:
                pass
            lines.append(title)
        return lines

    def quest_summary(self):
        lines = self.quest_lines()
        return "\n".join("- " + line for line in lines[:5]) if lines else "No active ToonTasks detected."

    def nearest_cog(self, quest):
        """Find a live street Cog matching the active CogQuest's location/type/level constraints."""
        try:
            from toontown.quest import Quests
            from toontown.suit import SuitDNA
            place = self.place()
            zone_id = _g(place, "zoneId")
            if quest is not None and hasattr(quest, "isLocationMatch") and zone_id is not None and not quest.isLocationMatch(zone_id):
                return None
            cog_type = quest.getCogType() if quest is not None and hasattr(quest, "getCogType") else Quests.Any
            min_level = quest.getCogLevel() if quest is not None and hasattr(quest, "getCogLevel") else 1
            quest_kind = quest.__class__.__name__ if quest is not None else ""
            here = self.pos()
            choices = []
            for suit in self.objects("DistributedSuit"):
                dna = _g(suit, "dna")
                name = _g(dna, "name")
                if not name:
                    continue
                if quest_kind.startswith("Skelecog") and not _g(suit, "isSkeleton", 0):
                    continue
                if quest_kind.startswith("SkeleRevive") and not (_g(suit, "getSkeleRevives", lambda: 0)() > 0):
                    continue
                if cog_type is not Quests.Any and cog_type != Quests.Any:
                    if cog_type in ("c", "l", "m", "s"):
                        if SuitDNA.getSuitDept(name) != cog_type:
                            continue
                    elif name != cog_type:
                        continue
                level_fn = _g(suit, "getActualLevel")
                level = level_fn() if callable(level_fn) else _g(suit, "level", 1)
                if level < min_level:
                    continue
                hp = _g(suit, "currHP", 1)
                if hp <= 0:
                    continue
                pos = self.obj_pos(suit)
                dist2 = sum((pos[i] - here[i]) ** 2 for i in range(3))
                choices.append((dist2, suit))
            return self._pick(choices)
        except Exception:
            return None

    def nearest_recovery_cog(self, quest):
        try:
            from toontown.quest import Quests
            from toontown.suit import SuitDNA
            place = self.place()
            zone_id = _g(place, "zoneId")
            if hasattr(quest, "isLocationMatch") and zone_id is not None and not quest.isLocationMatch(zone_id):
                return None
            holder = quest.getHolder()
            holder_type = quest.getHolderType()
            here = self.pos()
            choices = []
            for suit in self.objects("DistributedSuit"):
                dna = _g(suit, "dna")
                name = _g(dna, "name")
                if not name:
                    continue
                if holder is not Quests.Any and holder != Quests.Any:
                    if holder_type == "type" and name != holder:
                        continue
                    if holder_type == "track" and SuitDNA.getSuitDept(name) != holder:
                        continue
                    if holder_type == "level":
                        fn = _g(suit, "getActualLevel")
                        level = fn() if callable(fn) else _g(suit, "level", 0)
                        if level != holder:
                            continue
                if _g(suit, "currHP", 1) <= 0:
                    continue
                pos = self.obj_pos(suit)
                dist2 = sum((pos[i] - here[i]) ** 2 for i in range(3))
                choices.append((dist2, suit))
            return self._pick(choices)
        except Exception:
            return None

    def nearest_fishing_spot(self, quest):
        try:
            place = self.place()
            zone_id = _g(place, "zoneId")
            if hasattr(quest, "isLocationMatch") and zone_id is not None and not quest.isLocationMatch(zone_id):
                return None
            here = self.pos()
            choices = []
            for spot in self.objects("DistributedFishingSpot"):
                node = _g(spot, "nodePath")
                if node is None or node.isEmpty() or _g(spot, "av") not in (None, self.av):
                    continue                                   # missing, or somebody is already fishing there
                p = node.getPos(builtins.render)
                pos = (p[0], p[1], p[2])
                dist2 = sum((pos[i] - here[i]) ** 2 for i in range(3))
                choices.append((dist2, spot))
            return self._pick(choices)
        except Exception:
            return None

    def fishing_spot_pos(self, spot):
        p = spot.nodePath.getPos(builtins.render)
        return (p[0], p[1], p[2])

    ENTER_TIMEOUT = 8.0      # seconds to wait for the server to put the toon on the pier before trying again

    def enter_fishing(self, spot):
        """The same path as walking into the pier's collision sphere."""
        try:
            if self.fishing_entry_pending():
                return True
            place = self.place()
            if place is None or place.fsm.getCurrentState().getName() not in ("walk", "swim"):
                return False
            self._fish_enter_at = time.monotonic()
            enter = _g(spot, "_DistributedFishingSpot__handleEnterSphere")
            if enter is not None:
                enter(None)
            else:
                spot.d_requestEnter()
            return True
        except Exception as e:
            self._fish_enter_at = None
            self.last_error = repr(e)
            return False

    def active_fishing_spot(self):
        for spot in self.objects("DistributedFishingSpot"):
            if _g(spot, "localToonFishing", 0) and _g(spot, "av") is self.av:
                self._fish_enter_at = None
                return spot
        self._fish_exit_requested = False
        return None

    def fishing_entry_pending(self):
        at = getattr(self, "_fish_enter_at", None)
        return at is not None and time.monotonic() - at < self.ENTER_TIMEOUT

    def leave_fishing(self, spot):
        """Get off the pier the way the exit button does."""
        if getattr(self, "_fish_exit_requested", False):
            return True
        try:
            leave = _g(spot, "_DistributedFishingSpot__userExit")
            if leave is not None:
                leave()
            else:
                spot.d_requestExit()
            self._fish_exit_requested = True
            return True
        except Exception as e:
            self.last_error = repr(e)
            return False

    RECAST_AFTER = 7.0      # seconds in the water without a bite before casting again

    def _shadow_at(self, target, ahead):
        """(x, y) of a fish shadow `ahead` seconds from now, read from its own swim interval."""
        track = _g(target, "track")
        try:
            if track is not None and track.isPlaying():
                now = track.getT()
                track.setT(min(now + ahead, track.getDuration()))
                p = target.getPos(builtins.render)
                track.setT(now)
                return p[0], p[1]
        except Exception:
            pass
        p = target.getPos(builtins.render)
        return p[0], p[1]

    def last_fish(self):
        """Name and weight of the newest fish in the bucket, for the catch message."""
        try:
            fish = self.av.fishTank.getFish()[-1]
            return "%s (%d oz)" % (fish.getSpeciesName(), fish.getWeight())
        except Exception:
            return "a fish"

    def line_out(self, spot):
        """True while the last cast is still being decided (walking off now would throw away the bean and the fish)."""
        try:
            state = spot.fsm.getCurrentState().getName()
            if state in ("localCasting", "distCasting", "waitForAI"):
                return True
            if state == "fishing":
                return time.monotonic() - getattr(self, "_cast_at", 0.0) < self.RECAST_AFTER
            if state == "reward":
                track = _g(spot, "track")
                return track is not None and track.isPlaying()
        except Exception:
            pass
        return False

    def cast_tick(self, spot):
        """Drive one step of the fishing pier's own state machine: aim at the nearest fish shadow and cast. Returns a status line."""
        try:
            state = spot.fsm.getCurrentState().getName()
            if state == "waiting":
                spot.fsm.request("localAdjusting")
                state = "localAdjusting"
            if state == "reward":
                track = _g(spot, "track")
                if track is not None and track.isPlaying():
                    return "Reeling in the catch."
                spot.fsm.request("localAdjusting")
                state = "localAdjusting"
            if state == "localAdjusting":
                from anywhere_agent import fishaim, geometry
                targets = list(_g(_g(spot, "pond"), "targets", {}).values())
                if not targets:
                    return "Waiting for fish to appear."
                origin = spot.angleNP.getPos(builtins.render)
                water = _g(spot, "waterLevel", 0.0)
                best = None
                for target in targets:
                    shot = fishaim.aim((origin[0], origin[1]), lambda ahead, t=target: self._shadow_at(t, ahead), water)
                    power, dx, dy, lead, drift = shot
                    if math.hypot(dx, dy) > fishaim.reach(water) + 1.0:
                        continue                                    # out of casting range
                    rank = (round(drift, 1), math.hypot(dx, dy))    # a resting shadow is the surest bite, then the nearest
                    if best is None or rank < best[0]:
                        best = (rank, shot)
                if best is None:
                    return "No fish within casting range."
                power, dx, dy, lead, drift = best[1]
                spot.angleNP.setH(builtins.render, geometry.heading_error(dx, dy))     # Panda heading: + is left
                spot.power = power
                spot.fsm.request("localCasting")
                self._cast_at = time.monotonic()
                return "Casting at a fish %.1f m out (power %.2f, lands in %.1f s)." % (math.hypot(dx, dy), power, lead)
            if state == "fishing" and time.monotonic() - getattr(self, "_cast_at", 0.0) > self.RECAST_AFTER:
                spot.fsm.request("localAdjusting")                  # no bite: the shadow moved on, so aim again
                return "No bite, casting again."
            if state in ("fishing", "distCasting", "localCasting"):
                return "Waiting for a bite."
            return "Fishing state: " + state
        except Exception as exc:
            return "Fishing adapter error: %s" % exc

    def fish_task_tick(self, entry, quest):
        """A fishing task: cast until the task has what it needs, then get off the pier."""
        spot = self.active_fishing_spot()
        if entry.progress & 65535 >= quest.getNumItems():
            if spot is not None:
                self.leave_fishing(spot)
            return "Fishing objective complete; returning to task NPC."
        if spot is None:
            return "Waiting for fishing spot entry." if self.fishing_entry_pending() else "Walking to a fishing spot."
        count, cap = self.fish_tank()
        if count >= cap:
            self.leave_fishing(spot)
            return "Bucket full; leaving to sell."
        return self.cast_tick(spot)

    # ---- auto fishing: bucket, jellybeans, the Fisherman ----
    def fish_tank(self):
        """(fish carried, bucket size)."""
        try:
            return len(self.av.fishTank), int(self.av.getMaxFishTank())
        except Exception:
            return 0, 20

    def jellybeans(self):
        try:
            return int(self.av.getMoney())
        except Exception:
            return 0

    def cast_cost(self):
        try:
            from toontown.fishing import FishGlobals
            return int(FishGlobals.getCastCost(self.av.getFishingRod()))
        except Exception:
            return 1

    def fisherman(self):
        try:
            here, choices = self.pos(), []
            for npc in self.objects("DistributedNPCFisherman"):
                p = self.obj_pos(npc)
                choices.append((sum((p[i] - here[i]) ** 2 for i in range(3)), npc))
            return self._pick(choices)
        except Exception:
            return None

    def talk_fisherman(self, npc):
        try:
            if self.place_state() != "walk":
                return False
            npc.handleCollisionSphereEnter(None)
            return True
        except Exception as e:
            self.last_error = repr(e)
            return False

    def sell_fish(self):
        """If the Fisherman's sell window is open, press its OK button (sell everything). True when pressed."""
        for npc in self.objects("DistributedNPCFisherman"):
            if _g(npc, "fishGui") is not None:
                try:
                    builtins.messenger.send(npc.fishGuiDoneEvent, [1])
                    return True
                except Exception as e:
                    self.last_error = repr(e)
        return False

    def npc_zone(self, npc_id):
        try:
            from toontown.toon import NPCToons
            for zone_id, npc_ids in NPCToons.zone2NpcDict.items():
                if npc_id in npc_ids:
                    return zone_id
            desc = NPCToons.NPCToonDict.get(npc_id)
            if desc:
                return desc[0]
        except Exception:
            pass
        return None

    def in_dynamic_zone(self):
        try:
            from toontown.hood import ZoneUtil
            return ZoneUtil.isDynamicZone(self.place().getZoneId())
        except Exception:
            return False

    def current_canonical_zone(self):
        try:
            from toontown.hood import ZoneUtil
            return _canon(ZoneUtil, self.place().getZoneId())
        except Exception:
            return None

    def zone_name(self, zone):
        try:
            from toontown.toonbase import TTLocalizer
            n = TTLocalizer.GlobalStreetNames.get(zone)
            if n:
                return n[-1] if isinstance(n, (tuple, list)) else str(n)
        except Exception:
            pass
        return "zone %s" % zone

    DOOR_R, TUNNEL_R, NPC_R, TROLLEY_R = 5.0, 9.0, 4.0, 6.0

    def trigger_zones(self):
        """Everything that fires when the toon walks into it, as [(x, y, radius, key)]: doors enter the building, tunnel mouths leave the
        street, NPCs open a dialogue, the trolley boards. The router keeps clear of them unless one is the target."""
        out = []
        try:
            for door in self.objects("DistributedDoor"):
                try:
                    p = door.getDoorNodePath().getPos(builtins.render)
                    out.append((p[0], p[1], self.DOOR_R, ("building", id(door))))
                except Exception:
                    pass
            for e in self.tunnel_exits():
                p = e["origin"].getPos(builtins.render)
                out.append((p[0], p[1], self.TUNNEL_R, ("tunnel", e["event"])))
            for npc in self.objects("DistributedNPC"):
                try:
                    p = self.obj_pos(npc)
                    out.append((p[0], p[1], self.NPC_R, ("npc", _g(npc, "npcId"))))
                except Exception:
                    pass
            for t in self.objects("DistributedTrolley"):
                p = self.obj_pos(t)
                out.append((p[0], p[1], self.TROLLEY_R, ("trolley", id(t))))
        except Exception:
            pass
        return out

    def street_waypoints(self):
        """Places to walk to so every part of the street loads: [(id, x, y, z)]. A street is cut into visibility groups and the Cogs in
        a group only exist on the client while the toon is near it, so a street has to be walked to be scanned. Falls back to the
        street's tunnel mouths when the loader's groups are not available."""
        out = []
        try:
            loader = builtins.base.cr.playGame.hood.loader
            for zid, np_ in sorted(loader.zoneDict.items()):
                tb = np_.getTightBounds(builtins.render)
                if not tb:
                    continue
                lo, hi = tb
                out.append(("vg%s" % zid, (lo[0] + hi[0]) / 2.0, (lo[1] + hi[1]) / 2.0, (lo[2] + hi[2]) / 2.0))
        except Exception:
            out = []
        if not out:
            ex = [(e, e["origin"].getPos(builtins.render)) for e in self.tunnel_exits()]
            if ex:
                cx = sum(p[0] for _, p in ex) / len(ex)
                cy = sum(p[1] for _, p in ex) / len(ex)
                for e, p in ex:
                    d = max(1.0, ((cx - p[0]) ** 2 + (cy - p[1]) ** 2) ** 0.5)
                    k = min(1.0, 20.0 / d)                 # 20 m short of the mouth, so walking there does not take the tunnel
                    out.append(("tn%s" % e["zone"], p[0] + (cx - p[0]) * k, p[1] + (cy - p[1]) * k, p[2]))
        return out

    def tunnel_exits(self):
        """Tunnels visible from here: [{'origin', 'event', 'zone' (where it leads), 'dist'}], the same nodes the router uses."""
        out = []
        try:
            from toontown.hood import ZoneUtil
            current = _canon(ZoneUtil, self.place().getZoneId())
            here = self.pos()
            matches = builtins.render.findAllMatches("**/toph_*")
            for i in range(matches.getNumPaths()):
                origin = matches.getPath(i)
                parts = origin.getName().split("_")
                if len(parts) < 3:
                    continue
                try:
                    dest = _canon(ZoneUtil, int(parts[2]))
                except Exception:
                    continue
                if dest == current:
                    continue
                p = origin.getPos(builtins.render)
                out.append({"origin": origin, "event": "entertunnel_trigger_" + parts[1] + "_" + parts[2], "zone": dest,
                            "dist": ((p[0] - here[0]) ** 2 + (p[1] - here[1]) ** 2) ** 0.5})
        except Exception:
            pass
        return out

    def scan_cogs(self):
        """Every Cog loaded in this zone: [{'name', 'dept', 'level', 'skele'}] (the map keeps these so tasks can find them later)."""
        out = []
        try:
            from toontown.suit import SuitDNA
            for suit in self.objects("DistributedSuit"):
                name = _g(_g(suit, "dna"), "name")
                if not name or (_g(suit, "currHP", 1) or 0) <= 0:
                    continue
                fn = _g(suit, "getActualLevel")
                out.append({"name": name, "dept": SuitDNA.getSuitDept(name), "level": int(fn() if callable(fn) else _g(suit, "level", 1)),
                            "skele": bool(_g(suit, "isSkeleton", 0))})
        except Exception:
            pass
        return out

    def cog_matcher(self, quest):
        """What a task wants, in a form the map can test against remembered sightings: zone_ok(zone), spec, a search key and a label."""
        spec, zone_ok, key, label = {}, (lambda z: True), "cog:any", "any Cog"
        try:
            from toontown.quest import Quests
            if quest is not None:
                ctype = quest.getCogType() if hasattr(quest, "getCogType") else Quests.Any
                if ctype is not Quests.Any and ctype != Quests.Any:
                    spec["type"] = ctype
                lvl = quest.getCogLevel() if hasattr(quest, "getCogLevel") else 1
                if lvl and lvl > 1:
                    spec["min_level"] = lvl
                if quest.__class__.__name__.startswith("Skelecog"):
                    spec["skele"] = True
                if hasattr(quest, "isLocationMatch"):
                    zone_ok = quest.isLocationMatch
                key = "cog:%s:%s:%s" % (spec.get("type", "*"), spec.get("min_level", 1), int(bool(spec.get("skele"))))
                label = "%s%s Cog" % ("skele" if spec.get("skele") else "", spec.get("type", "any"))
        except Exception:
            pass
        return {"spec": spec, "zone_ok": zone_ok, "key": key, "label": label}

    def navigation_goal(self, target_zone, avoid_zones=None):
        """Pick the next link tunnel toward a quest zone, or roam to an unvisited zone for Anywhere tasks."""
        try:
            from toontown.hood import ZoneUtil
            current = _canon(ZoneUtil, self.place().getZoneId())
            hood_mgr = builtins.base.cr.hoodMgr
            if not isinstance(target_zone, int) or target_zone <= 0:
                avoid = set(avoid_zones or ())
                choices = []
                matches = builtins.render.findAllMatches("**/toph_*")
                for i in range(matches.getNumPaths()):
                    origin = matches.getPath(i)
                    parts = origin.getName().split("_")
                    if len(parts) < 3:
                        continue
                    hood_name, zone_text = parts[1], parts[2]
                    try:
                        zone_id = _canon(ZoneUtil, int(zone_text))
                    except Exception:
                        continue
                    if zone_id == current or zone_id in avoid:
                        continue
                    p = origin.getPos(builtins.render)
                    here = self.pos()
                    dist2 = (p[0] - here[0]) ** 2 + (p[1] - here[1]) ** 2 + (p[2] - here[2]) ** 2
                    event = "entertunnel_trigger_" + hood_name + "_" + zone_text
                    choices.append((dist2, origin, event, zone_id))
                if not choices:
                    return None
                _, origin, event, zone_id = min(choices, key=lambda item: item[0])
                return (origin, event, zone_id)

            target = _canon(ZoneUtil, target_zone)
            if current == target:
                return None
            current_hood = ZoneUtil.getCanonicalHoodId(current)
            target_hood = ZoneUtil.getCanonicalHoodId(target)
            if current_hood != target_hood:
                next_zone = current_hood if current != current_hood else target_hood
            elif current != current_hood and target != current_hood:
                next_zone = current_hood
            else:
                next_zone = target
            next_hood = ZoneUtil.getCanonicalHoodId(next_zone)
            hood_name = hood_mgr.getNameFromId(next_hood)
            origin = builtins.render.find("**/toph_" + hood_name + "_" + str(next_zone))
            if origin.isEmpty():
                return None
            event = "entertunnel_trigger_" + hood_name + "_" + str(next_zone)
            return (origin, event, next_zone)
        except Exception:
            return None

    def tunnel_pos(self, origin):
        p = origin.getPos(builtins.render)
        return (p[0], p[1], p[2])

    def enter_tunnel(self, event):
        try:
            place = self.place()
            if place is None or place.fsm.getCurrentState().getName() != "walk":
                return False
            # the game registers this as handler(requestStatus, collEntry): the collision entry is the event's own argument,
            # so an event sent without it raised a TypeError (the bot's old "tunnel is not ready")
            builtins.messenger.send(event, [None])
            return True
        except Exception as e:
            self.last_error = repr(e)
            return False

    def interact_npc(self, npc_id):
        """Enter the same NPC interaction path used by the game's collision trigger."""
        npc = self.npc(npc_id)
        place = self.place()
        if npc is None or place is None:
            return False
        try:
            if place.fsm.getCurrentState().getName() not in ("walk", "swim"):
                return False
            handler = _g(npc, "handleCollisionSphereEnter")
            if not callable(handler):
                return False
            handler(None)
            self._active_npc_id = npc_id
            return True
        except Exception:
            return False

    def npc_interaction_tick(self, selected_quest_id=None):
        """Advance NPC quest pages and make explicit quest/track choices through the client's own handlers."""
        if self.place_state() != "quest":
            self._active_npc_id = None
            return None
        npc_id = getattr(self, "_active_npc_id", None)
        npc = self.npc(npc_id) if npc_id is not None else None
        if npc is None:
            return "Waiting for the NPC response."
        try:
            quest_gui = _g(npc, "questChoiceGui")
            if quest_gui is not None:
                posters = _g(quest_gui, "questChoicePosters", []) or []
                choices = []
                for poster in posters:
                    button = _g(poster, "chooseButton")
                    try:
                        args = button["extraArgs"] or []
                    except Exception:
                        args = _g(button, "extraArgs", []) or []
                    if args:
                        choices.append(args[0])
                if choices:
                    choice = selected_quest_id if selected_quest_id in choices else choices[0]
                    npc.sendChooseQuest(choice)
                    return "Selected NPC task offer %s." % choice
                return "Waiting for NPC task choices."
            track_gui = _g(npc, "trackChoiceGui")
            if track_gui is not None:
                posters = _g(track_gui, "trackChoicePosters", []) or []
                tracks = []
                for poster in posters:
                    button = _g(poster, "chooseButton")
                    try:
                        args = button["extraArgs"] or []
                    except Exception:
                        args = _g(button, "extraArgs", []) or []
                    if args:
                        tracks.append(args[0])
                if tracks:
                    try:
                        counts = [(sum(self.num_item(track, level) for level in range(7)), track) for track in tracks]
                        choice = max(counts)[1]
                    except Exception:
                        choice = tracks[0]
                    npc.sendChooseTrack(choice)
                    return "Selected gag track %s." % choice
                return "Waiting for gag-track choices."
            event = npc.uniqueName("doneChatPage")
            accepting = _g(npc, "isAccepting")
            if callable(accepting) and accepting(event):
                builtins.messenger.send(event)
                return "Advanced NPC dialogue."
            movie = _g(npc, "curQuestMovie")
            if movie is not None:
                timeout = _g(movie, "timeout")
                if callable(timeout):
                    timeout(fFinish=1)
                    return "Finished scripted NPC dialogue."
            return "Waiting for NPC dialogue."
        except Exception as exc:
            return "NPC dialogue adapter error: %s" % exc

    def nearest_building_door(self, quest):
        try:
            place = self.place()
            zone_id = _g(place, "zoneId")
            if hasattr(quest, "isLocationMatch") and zone_id is not None and not quest.isLocationMatch(zone_id):
                return None
            from toontown.quest import Quests
            wanted_track = quest.getBuildingTrack()
            wanted_floors = quest.getNumFloors()
            doors = self.objects("DistributedDoor")
            here = self.pos()
            choices = []
            for building in self.objects("DistributedBuilding"):
                if wanted_track is not Quests.Any and _g(building, "track") != wanted_track:
                    continue
                floors = _g(building, "numFloors", None)
                if floors is not None and floors != wanted_floors:
                    continue
                block = _g(building, "block")
                for door in doors:
                    if _g(door, "block") != block:
                        continue
                    try:
                        if not callable(_g(door, "getDoorNodePath")):
                            continue
                        p = door.getDoorNodePath().getPos(builtins.render)
                        pos = (p[0], p[1], p[2])
                        dist2 = sum((pos[i] - here[i]) ** 2 for i in range(3))
                        choices.append((dist2, door))
                    except Exception:
                        continue
            return self._pick(choices)
        except Exception:
            return None

    def door_pos(self, door):
        p = door.getDoorNodePath().getPos(builtins.render)
        return (p[0], p[1], p[2])

    def enter_building(self, door):
        try:
            place = self.place()
            if place is None or place.fsm.getCurrentState().getName() != "walk":
                return False
            door.doorTrigger()
            return True
        except Exception:
            return False


    # ---- NPCs that are not a fixed id (HQ officers, tailors), shops, trolley ----
    def npc_type(self, npc_id):
        try:
            from toontown.toon import NPCToons
            return NPCToons.NPCToonDict[npc_id][5]
        except Exception:
            return None

    def turnin_npc(self, to_npc):
        """The loaded NPC that can take a task: the exact NPC, or any HQ officer / tailor / NPC for the special targets."""
        from anywhere_agent import turnin
        kind = turnin.special_kind(to_npc)
        return self.npc(to_npc) if kind is None else self.nearest_npc_of_kind(kind)

    def nearest_npc_of_kind(self, kind):
        from anywhere_agent import turnin
        try:
            here, best = self.pos(), None
            for o in self.objects("DistributedNPC"):
                npc_id = _g(o, "npcId")
                if npc_id is None or not turnin.matches(kind, self.npc_type(npc_id)):
                    continue
                p = self.obj_pos(o)
                d = sum((p[i] - here[i]) ** 2 for i in range(3))
                if best is None or d < best[0]:
                    best = (d, o)
            return best[1] if best else None
        except Exception:
            return None

    def special_npc_zone(self, kind):
        """Interior zone of the HQ / tailor / Gag Shop clerk in the hood the toon is in."""
        from anywhere_agent import turnin
        want = turnin.wanted_type(kind)
        if want is None:
            return None
        try:
            from toontown.toon import NPCToons
            from toontown.hood import ZoneUtil
            hood = ZoneUtil.getCanonicalHoodId(self.place().getZoneId())
            for desc in NPCToons.NPCToonDict.values():
                if desc[5] == want and ZoneUtil.getCanonicalHoodId(desc[0]) == hood:
                    return desc[0]
        except Exception:
            pass
        return None

    def _nearest_door(self, doors):
        here, best = self.pos(), None
        for door in doors:
            try:
                p = door.getDoorNodePath().getPos(builtins.render)
            except Exception:
                continue
            d = sum((p[i] - here[i]) ** 2 for i in range(3))
            if best is None or d < best[0]:
                best = (d, door)
        return best[1] if best else None

    def door_into_zone(self, zone_id):
        """A loaded door that leads into the building interior `zone_id` (interior zones are branch + 500 + block)."""
        return self._nearest_door([d for d in self.objects("DistributedDoor") if _g(d, "otherZoneId") == zone_id])

    def in_toon_interior(self):
        try:
            from toontown.hood import ZoneUtil
            zid = self.place().getZoneId()
            return bool(ZoneUtil.isInterior(zid)) and not ZoneUtil.isDynamicZone(zid)
        except Exception:
            return False

    def interior_exit_door(self):
        try:
            from toontown.hood import ZoneUtil
            zid = self.place().getZoneId()
            return self._nearest_door([d for d in self.objects("DistributedDoor")
                                       if _g(d, "zoneId") == zid and ZoneUtil.isInterior(_g(d, "zoneId", 0))])
        except Exception:
            return None

    def quest_carry_limit(self):
        try:
            return int(self.av.getQuestCarryLimit())
        except Exception:
            return 1

    def trolley(self):
        try:
            here, best = self.pos(), None
            for o in self.objects("DistributedTrolley"):
                p = self.obj_pos(o)
                d = sum((p[i] - here[i]) ** 2 for i in range(3))
                if best is None or d < best[0]:
                    best = (d, o)
            return best[1] if best else None
        except Exception:
            return None

    def board_trolley(self, trolley):
        """Same entry the game's trolley collision sphere uses."""
        try:
            if self.place_state() != "walk":
                return False
            trolley.handleEnterTrolleySphere(None)
            return True
        except Exception:
            return False

    def purchase_select(self, track, level):
        """Press a gag in the Gag Shop: the same event the inventory buttons send (one gag per jellybean)."""
        builtins.messenger.send("inventory-selection", [track, level])

    def purchase_leave(self):
        for clerk in self.objects("DistributedNPCClerk"):
            purchase = _g(clerk, "purchase")
            if purchase is not None:
                try:
                    purchase.handleDone(0)
                    return True
                except Exception:
                    pass
        return False

    # ---- place / battle ----
    def place(self):
        pg = _g(builtins.base.cr, "playGame")
        return pg.getPlace() if pg else None

    def place_state(self):
        pl = self.place()
        try:
            return pl.fsm.getCurrentState().getName()
        except Exception:
            return None

    def town_battle(self):
        pl = self.place()
        tb = _g(pl, "townBattle")
        if tb is None:
            hood = _g(_g(builtins.base.cr, "playGame"), "hood")
            tb = _g(_g(hood, "loader"), "townBattle")
        return tb

    def battle_state(self):
        tb = self.town_battle()
        try:
            return tb.fsm.getCurrentState().getName()
        except Exception:
            return None

    def gag_stats(self):
        """Every attack gag with the real numbers for this toon: stock, damage at the toon's experience (organic bonus included),
        accuracy and whether it hits every Cog. Straight from ToontownBattleGlobals, so it matches what the battle will do."""
        from anywhere_agent.gagpick import ATTACK_TRACKS, Gag
        out = []
        try:
            from toontown.toonbase import ToontownBattleGlobals as BG
            av = self.av
            for track in ATTACK_TRACKS:
                try:
                    exp = av.experience.getExp(track)
                except Exception:
                    exp = 0
                for level in range(BG.MAX_LEVEL_INDEX + 1):
                    count = self.num_item(track, level)
                    if count <= 0:
                        continue
                    try:
                        organic = bool(av.checkGagBonus(track, level))
                    except Exception:
                        organic = False
                    dmg = BG.getAvPropDamage(track, level, exp, organic)
                    out.append(Gag(track, level, count, int(dmg), int(BG.AvPropAccuracy[track][level]), bool(BG.isGroup(track, level))))
        except Exception:
            pass
        return out

    def gag_name(self, track, level):
        try:
            from toontown.toonbase import TTLocalizer
            return TTLocalizer.BattleGlobalAvPropStrings[track][level]
        except Exception:
            return "track %d level %d" % (track, level)

    def gag_track_name(self, track):
        try:
            from toontown.toonbase import TTLocalizer
            return TTLocalizer.BattleGlobalTracks[track]
        except Exception:
            return "track %d" % track

    def num_item(self, track, level):
        try:
            return self.av.inventory.numItem(track, level)
        except Exception:
            return 0

    def battle_cogs(self):
        """Cogs of the battle the local toon is in, in the order TownBattle indexes them."""
        for o in list(builtins.base.cr.doId2do.values()):
            if type(o).__name__ in ("DistributedBattle", "DistributedBattleBldg", "DistributedBattleFinal"):
                if self.av.doId in (_g(o, "toons", []) or []) or self.av in (_g(o, "toons", []) or []):
                    suits = _g(o, "activeSuits", None) or _g(o, "suits", []) or []
                    return [{"hp": _g(s, "currHP", 1), "level": _g(s, "level", 1)} for s in suits]
        return []

    # ---- objects ----
    def objects(self, prefix):
        return [o for o in list(builtins.base.cr.doId2do.values()) if type(o).__name__.startswith(prefix)]

    def npc(self, npc_id):
        for o in self.objects("DistributedNPC"):
            if _g(o, "npcId") == npc_id:
                return o
        return None

    def obj_pos(self, o):
        try:
            p = o.getPos(builtins.render)
        except Exception:
            p = o.nodePath.getPos(builtins.render)       # distributed objects such as treasures keep their model in .nodePath
        return (p[0], p[1], p[2])

    def nearest_treasure(self):
        """Nearest laff treasure lying in the playground (DistributedTreasure subclasses; walking into one heals the toon)."""
        try:
            here, choices = self.pos(), []
            for o in list(builtins.base.cr.doId2do.values()):
                if not type(o).__name__.endswith("Treasure"):
                    continue
                np_ = _g(o, "nodePath")
                if np_ is None or np_.isEmpty():
                    continue
                p = self.obj_pos(o)
                choices.append((sum((p[i] - here[i]) ** 2 for i in range(3)), o))
            return self._pick(choices)
        except Exception:
            return None

    def grab_treasure(self, treasure):
        """The same call the treasure's collision sphere makes."""
        try:
            treasure.handleEnterSphere(None)
            return True
        except Exception:
            return False

    # ---- input ----
    def input_set(self, name, on):
        _input_state().set(name, on, inputSource=BOT_SRC)

    def input_is_set(self, name):
        return bool(_input_state().isSet(name))

    def physical_down(self):
        """A real key or the on-screen thumb stick in use (the web client's touch controls bypass inputState).
        Sets last_human to what was seen so the pause message can say why."""
        try:
            import webui_core as wc  # present in the Toontown: Anywhere web client only
            if any(abs(v) > 0.05 for v in wc._analog) or any(wc._dirs.values()):
                self.last_human = "touch controls"
                return True
        except Exception:
            pass
        try:
            from panda3d.core import KeyboardButton
            mw = builtins.base.mouseWatcherNode
            # Keyboard movement keys only. Mouse buttons are deliberately NOT watched: on a touch screen every finger on the
            # screen (camera drag, menu taps, a button's release) is a "mouse button", and the game has no click-to-walk, so
            # counting them paused the bot whenever the menu was closed or a touch lingered.
            named = [("up", KeyboardButton.up()), ("down", KeyboardButton.down()), ("left", KeyboardButton.left()),
                     ("right", KeyboardButton.right()), ("control", KeyboardButton.control()), ("space", KeyboardButton.space())]
            named += [(ch, KeyboardButton.ascii_key(ch)) for ch in "wasd"]
            for name, btn in named:
                if mw.is_button_down(btn):
                    self.last_human = "key " + name
                    return True
            return False
        except Exception:
            return False

    def complete(self, entry):
        """True when the quest tuple is finished (ready to turn in)."""
        try:
            from toontown.quest import Quests
            q = Quests.getQuest(entry.quest_id)
            desc = [entry.quest_id, entry.from_npc, entry.to_npc, entry.reward_id, entry.progress]
            return q.getCompletionStatus(self.av, desc) == Quests.COMPLETE
        except Exception:
            return False
