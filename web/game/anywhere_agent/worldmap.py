"""What the bot knows about the world, learned as it travels and kept between sessions.

 * Connections: every zone it visits reports which tunnels it can see and where they lead, so routes are planned over real links
   (breadth-first search), not guessed from zone numbers. Tunnels are two-way, so each sighting adds both directions.
 * Cogs: on every street it records which Cogs are loaded (name, department, level, skeleton) and when. A task that needs a
   particular Cog asks "which street should I try next?" and gets streets with recent matching sightings first, then streets it has
   not scanned yet (nearest first, preferring hoods where that department has been seen), then streets scanned long ago (Cogs respawn).
   A street scanned recently without a match is left alone for a few minutes so the bot does not shuttle between two streets.
 * Other searches (Cog buildings, anything without per-Cog sightings) use the same bookkeeping through named "notes".
Pure logic and JSON-friendly; times are wall-clock seconds supplied by the caller."""
from collections import deque

SIGHT_TTL = 900.0       # a sighting older than this is stale: Cogs come and go
MISS_COOLDOWN = 240.0   # leave a street alone this long after scanning it without finding what was wanted
MAX_ZONES = 160


def hood_of(zone):
    return zone - zone % 1000


def is_playground(zone):
    return zone % 1000 == 0


def is_street(zone):
    """Street branch zones (x100..x499); 500 and up are building interiors."""
    return 0 < zone % 1000 < 500


class WorldMap:
    def __init__(self):
        self.edges = {}        # zone -> set of zones it has a tunnel to
        self.zones = {}        # zone -> {"t": last scan time, "c": [[name, dept, level, skele], ...], "n": {key: [found_t, miss_t]}, "v": visits}
        self.names = {}        # zone -> readable name
        self.hood_depts = {}   # hood -> {dept: sightings}
        self.dirty = False

    # ---- learning ----
    def observe(self, zone, exits, cogs, now, name=None):
        """The toon is in `zone`, sees tunnels to `exits`, and sees these Cogs (dicts with name/dept/level/skele)."""
        info = self.zones.setdefault(zone, {"t": None, "c": [], "n": {}, "v": 0})
        before = (frozenset(self.edges.get(zone, ())), len(info["c"]))
        info["t"] = now
        info["v"] += 1
        info["c"] = [[c.get("name", "?"), c.get("dept", "?"), int(c.get("level", 1)), 1 if c.get("skele") else 0] for c in cogs]
        for dest in exits:
            if dest != zone:
                self.edges.setdefault(zone, set()).add(dest)
                self.edges.setdefault(dest, set()).add(zone)
        for c in info["c"]:
            d = self.hood_depts.setdefault(hood_of(zone), {})
            d[c[1]] = d.get(c[1], 0) + 1
        if name:
            self.names[zone] = name
        self._trim()
        self.dirty = True
        return before != (frozenset(self.edges.get(zone, ())), len(info["c"]))

    def note(self, zone, key, found, now):
        """Record that a search `key` was (not) satisfied in `zone`."""
        info = self.zones.setdefault(zone, {"t": None, "c": [], "n": {}, "v": 0})
        n = info["n"].setdefault(key, [None, None])
        n[0 if found else 1] = now
        self.dirty = True

    def _trim(self):
        if len(self.zones) > MAX_ZONES:
            for z, _ in sorted(self.zones.items(), key=lambda kv: kv[1]["t"] or 0)[:len(self.zones) - MAX_ZONES]:
                del self.zones[z]

    # ---- routes ----
    def _bfs(self, src, dst):
        if src == dst:
            return [src]
        prev, seen, q = {}, {src}, deque([src])
        while q:
            cur = q.popleft()
            for nb in sorted(self.edges.get(cur, ())):
                if nb in seen:
                    continue
                seen.add(nb)
                prev[nb] = cur
                if nb == dst:
                    path = [nb]
                    while path[-1] in prev:
                        path.append(prev[path[-1]])
                    return path[::-1]
                q.append(nb)
        return None

    def route(self, src, dst):
        return self._bfs(src, dst)

    def next_hop(self, src, dst):
        path = self._bfs(src, dst)
        return path[1] if path and len(path) > 1 else None

    def hops(self, src, dst):
        path = self._bfs(src, dst)
        return None if path is None else len(path) - 1

    # ---- where to look ----
    def known_streets(self):
        z = set(self.zones) | set(self.edges)
        return sorted(x for x in z if is_street(x))

    def candidates(self, current, now, zone_ok=lambda z: True, sight_match=None, note_key=None, dept=None, min_level=1):
        """Streets to try, best first: [(zone, priority, reason)]. priority 0 recent sighting, 1 never scanned, 2 stale, 9 just checked."""
        out = []
        # stepping stones: a zone seen only as a tunnel destination (a playground, another hood) has never been visited, so its streets are
        # unknown; going there is how a bot that starts in an unmapped street discovers the rest of the world
        stones = sorted(z for z in self.edges if z not in self.zones and not is_street(z) and z != current)
        for z in stones:
            far = self.hops(current, z)
            out.append((z, 1, "unexplored exit: leads to more streets", (99 if far is None else far, 0)))
        for z in self.known_streets():
            if z == current or not zone_ok(z):
                continue
            info = self.zones.get(z)
            hops = self.hops(current, z)
            far = 99 if hops is None else hops
            affinity = self.hood_depts.get(hood_of(z), {}).get(dept, 0) if dept else 0
            scanned = info["t"] if info else None
            matches = [c for c in info["c"] if sight_match is None or sight_match({"name": c[0], "dept": c[1], "level": c[2], "skele": bool(c[3])})] if info else []
            n = (info or {}).get("n", {}).get(note_key) if note_key else None
            if scanned is not None and matches and now - scanned < SIGHT_TTL and sight_match is not None:
                out.append((z, 0, "saw %d matching Cog(s) %ds ago" % (len(matches), now - scanned), (far, -len(matches))))
            elif n and n[0] is not None and (n[1] is None or n[0] > n[1]) and now - n[0] < SIGHT_TTL:
                out.append((z, 0, "found it there %ds ago" % (now - n[0]), (far, 0)))
            elif scanned is None and not n:
                out.append((z, 1, "not scanned yet", (far, -affinity)))
            elif (scanned is not None and now - scanned >= SIGHT_TTL) or (n and n[1] is not None and now - n[1] >= SIGHT_TTL):
                out.append((z, 2, "last scanned %d min ago" % int((now - (scanned or n[1] or now)) // 60), (far, -affinity)))
            else:
                out.append((z, 9, "checked %ds ago, nothing" % (now - (scanned or (n[1] if n else now))), (far, -affinity)))
        out.sort(key=lambda t: (t[1], t[3]))
        return [(z, p, why) for z, p, why, _ in out]

    # ---- persistence ----
    def to_dict(self):
        return {"e": {str(z): sorted(v) for z, v in self.edges.items()},
                "z": {str(z): {"t": i["t"], "c": i["c"], "n": i["n"], "v": i["v"]} for z, i in self.zones.items()},
                "names": {str(z): n for z, n in self.names.items()},
                "hd": {str(h): d for h, d in self.hood_depts.items()}}

    @classmethod
    def from_dict(cls, d):
        m = cls()
        try:
            d = d or {}
            m.edges = {int(z): set(int(x) for x in v) for z, v in d.get("e", {}).items()}
            m.zones = {int(z): {"t": i.get("t"), "c": i.get("c", []), "n": i.get("n", {}), "v": i.get("v", 0)} for z, i in d.get("z", {}).items()}
            m.names = {int(z): n for z, n in d.get("names", {}).items()}
            m.hood_depts = {int(h): dict(v) for h, v in d.get("hd", {}).items()}
        except Exception:
            return cls()
        return m


# ---- matching a sighting against what a task wants (mirrors the live matcher in live.nearest_cog) ----
def cog_matches(spec, sight):
    """spec: {'type': 'c'|'l'|'m'|'s' (department), a Cog name, or None for any; 'min_level': int; 'skele': bool}."""
    t = spec.get("type")
    if spec.get("skele") and not sight.get("skele"):
        return False
    if t:
        if t in ("c", "l", "m", "s"):
            if sight.get("dept") != t:
                return False
        elif sight.get("name") != t:
            return False
    return sight.get("level", 1) >= spec.get("min_level", 1)
