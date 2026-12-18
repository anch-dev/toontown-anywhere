"""Obstacle-aware navigation. Pure logic: the caller supplies where the toon is, which way it faces, and how far it can walk freely in
several directions (a probe). Each tick `Navigator.decide()` returns the controls to hold.

How it works
 * Memory: every probe marks the cells it passed through as free and the cell where it hit something as a wall (a sparse 1 m grid).
 * Planning: A* over that grid toward the target, treating unexplored cells as open, so the toon heads straight for the target until it
   discovers a wall, then routes around the walls it knows. This is what gets it out of dead ends and around buildings.
 * Steering: it walks toward a waypoint a few metres down the route; a local check on the probe keeps it off the walls it is passing.
 * Recovery: not moving although it is trying to -> back up and turn (alternating sides), escalating; a sealed-in target, too many
   recoveries, or no new ground and no progress for a long time -> `give_up`, so the caller can drop the target instead of freezing.
Offsets are degrees relative to the heading, positive = left (Panda's +H)."""
import heapq
import math
import time

from anywhere_agent import geometry

OFFSETS = (-150, -120, -90, -60, -40, -25, -12, 0, 12, 25, 40, 60, 90, 120, 150, 180)
LOOK = 7.0           # metres probed
CLEAR = 2.5          # room wanted ahead before walking that way
CELL = 1.0           # map resolution (m)
GIVE_UP_AFTER = 40.0  # seconds with neither new ground nor a shorter distance
HARD_LIMIT = 240.0   # seconds on one target, whatever else happens
MAX_RECOVERIES = 6
REPLAN_EVERY = 0.8
MAX_EXPANSIONS = 5000
_NEIGH = [(1, 0, 1.0), (-1, 0, 1.0), (0, 1, 1.0), (0, -1, 1.0), (1, 1, 1.414), (1, -1, 1.414), (-1, 1, 1.414), (-1, -1, 1.414)]


class Action:
    __slots__ = ("left", "right", "forward", "reverse", "status", "event", "give_up")

    def __init__(self, left=False, right=False, forward=False, reverse=False, status="", event=None, give_up=False):
        self.left, self.right, self.forward, self.reverse = left, right, forward, reverse
        self.status, self.event, self.give_up = status, event, give_up


def _cell(x, y):
    return (int(math.floor(x / CELL)), int(math.floor(y / CELL)))


def _centre(c):
    return ((c[0] + 0.5) * CELL, (c[1] + 0.5) * CELL)


def _to_rel(pos, heading, x, y):
    """World point -> (right, forward) in the toon's frame."""
    dx, dy, r = x - pos[0], y - pos[1], math.radians(heading)
    return (dx * math.cos(r) + dy * math.sin(r), -dx * math.sin(r) + dy * math.cos(r))


class Navigator:
    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.reset()

    def reset(self):
        self.walls = set()
        self.seen = set()
        self._anchor = None
        self._anchor_t = 0.0
        self._maneuver = None
        self.recoveries = 0
        self._best = None
        self._best_t = 0.0
        self._cells = set()
        self._t0 = None
        self._path = None
        self._path_t = -99.0
        self._nopath = 0
        self._flip = 1
        self.side = 0

    # ---- map ----
    def _learn(self, pos, heading, free):
        if free is None:
            return
        for off, d in zip(OFFSETS, free):
            a = math.radians(heading + off)
            dx, dy = -math.sin(a), math.cos(a)
            hit = d < LOOK - 0.05
            reach = max(0.0, d - 0.2 if hit else d)
            t = 0.0
            while t <= reach:
                self.seen.add(_cell(pos[0] + dx * t, pos[1] + dy * t))
                t += CELL * 0.5
            if hit:
                self.walls.add(_cell(pos[0] + dx * (d + 0.2), pos[1] + dy * (d + 0.2)))
        self.walls.discard(_cell(pos[0], pos[1]))

    def _plan(self, start, goal, radius=2.0):
        """A* over the learned map; unexplored cells count as open. Returns a list of cells or None when sealed in.
        The route ends once it is within `radius` of the goal, and walls within a little more than that of the goal are ignored:
        tunnel mouths, doors and NPCs sit inside or against solid geometry, so the goal point itself is often 'walled in'."""
        sc, gc = _cell(*start), _cell(*goal)
        pad = 30
        x0, x1 = min(sc[0], gc[0]) - pad, max(sc[0], gc[0]) + pad
        y0, y1 = min(sc[1], gc[1]) - pad, max(sc[1], gc[1]) + pad
        reach = radius + 1.5
        span = int(math.ceil(reach / CELL))
        near_goal = {(gc[0] + i, gc[1] + j) for i in range(-span, span + 1) for j in range(-span, span + 1)
                     if math.hypot(i, j) * CELL <= reach}
        done_r = max(radius - 0.7, 1.0)
        walls = self.walls

        def passable(c):
            return c in near_goal or c not in walls

        def penalty(c):
            # stay off walls a little: cells next to a known wall cost more but stay usable (doorways must work)
            for di, dj, _ in _NEIGH:
                if (c[0] + di, c[1] + dj) in walls:
                    return 1.5
            return 0.0

        openq = [(0.0, 0.0, sc)]
        g = {sc: 0.0}
        came = {}
        n = 0
        while openq and n < MAX_EXPANSIONS:
            _, gcost, cur = heapq.heappop(openq)
            if gcost > g.get(cur, 1e18):
                continue
            n += 1
            if cur == gc or math.hypot(cur[0] - gc[0], cur[1] - gc[1]) * CELL <= done_r:
                path = [cur]
                while cur in came:
                    cur = came[cur]
                    path.append(cur)
                path.reverse()
                return path
            for di, dj, w in _NEIGH:
                nb = (cur[0] + di, cur[1] + dj)
                if not (x0 <= nb[0] <= x1 and y0 <= nb[1] <= y1) or not passable(nb):
                    continue
                if di and dj and not (passable((cur[0] + di, cur[1])) and passable((cur[0], cur[1] + dj))):
                    continue                                    # no squeezing diagonally between two wall corners
                step = w * (1.0 if nb in self.seen else 1.25) + penalty(nb)
                ng = gcost + step
                if ng < g.get(nb, 1e18):
                    g[nb] = ng
                    came[nb] = cur
                    heapq.heappush(openq, (ng + math.hypot(nb[0] - gc[0], nb[1] - gc[1]), ng, nb))
        return None

    def _line_free(self, a, b):
        dist = math.dist(a, b)
        steps = max(1, int(dist / (CELL * 0.5)))
        for i in range(1, steps + 1):
            t = i / steps
            if _cell(a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t) in self.walls:
                return False
        return True

    def _waypoint(self, pos, goal):
        path = self._path
        if not path:
            return goal
        # farthest route point (within 10 m) that is reachable in a straight, known-free line
        best = None
        for c in path:
            p = _centre(c)
            d = math.dist(pos, p)
            if d < 1.5:
                continue
            if d > 10.0:
                break
            if self._line_free(pos, p):
                best = p
        return best or _centre(path[min(1, len(path) - 1)])

    @staticmethod
    def _free_at(free, offset):
        """Free distance toward any offset: the worse of the two probed directions that bracket it."""
        if offset <= OFFSETS[0]:
            return free[0]
        if offset >= OFFSETS[-1]:
            return free[-1]
        for i in range(len(OFFSETS) - 1):
            if OFFSETS[i] <= offset <= OFFSETS[i + 1]:
                return min(free[i], free[i + 1])
        return free[len(free) // 2]

    @staticmethod
    def _turn(off, deadband=7.0):
        return off > deadband, off < -deadband

    # ---- main entry ----
    def decide(self, goal, pos, heading, free, goal_radius=2.0):
        now = self.clock()
        pos = (pos[0], pos[1])
        dist = math.dist(pos, goal)
        if self._t0 is None:
            self._t0 = now
        cell = (int(pos[0] // 3.0), int(pos[1] // 3.0))
        if cell not in self._cells:
            self._cells.add(cell)
            self._best_t = now
        if self._best is None or dist < self._best - 1.5:
            self._best, self._best_t = dist, now
        if now - self._best_t > GIVE_UP_AFTER or now - self._t0 > HARD_LIMIT:
            return Action(status="cannot get closer", event="no progress for %ds" % min(GIVE_UP_AFTER, now - self._best_t), give_up=True)

        self._learn(pos, heading, free)

        if self._maneuver is not None:
            kind, until, side = self._maneuver
            if now < until:
                return Action(reverse=(kind == "back"), left=side > 0, right=side < 0, status="backing out" if kind == "back" else "turning away")
            if kind == "back":
                self._maneuver = ("turn", now + 0.6, side)
                return Action(left=side > 0, right=side < 0, status="turning away")
            self._maneuver = None
            self._anchor, self._anchor_t = pos, now
            self._path_t = -99.0

        moved = self._anchor is None or math.dist(pos, self._anchor) >= 0.5
        if moved:
            self._anchor, self._anchor_t = pos, now
        elif now - self._anchor_t > 1.6:
            return self._recover(now, free)

        if free is None:
            rx, ry = _to_rel(pos, heading, *goal)
            off = geometry.heading_error(rx, ry)
            left, right = self._turn(off)
            return Action(left=left, right=right, forward=abs(off) < 40, status="walking (no obstacle probe)")

        if now - self._path_t > REPLAN_EVERY:
            self._path_t = now
            self._path = self._plan(pos, goal, goal_radius)
            if self._path is None:
                self._nopath += 1
            else:
                self._nopath = 0
        if self._path is None and self._nopath >= 3:
            return Action(status="no route", event="the target is walled in as far as I can tell", give_up=True)

        wp = self._waypoint(pos, goal)
        rx, ry = _to_rel(pos, heading, *wp)
        off = geometry.heading_error(rx, ry)
        wp_dist = math.hypot(rx, ry)
        need = max(0.8, min(wp_dist - 0.4, CLEAR))
        if self._free_at(free, off) >= need:
            left, right = self._turn(off)
            return Action(left=left, right=right, forward=abs(off) < 40, status="walking")

        # the way to the waypoint is physically blocked right now: take the best free direction nearby
        cand = [(abs(geometry.wrap180(o - off)), o) for o, f in zip(OFFSETS, free) if f >= need and abs(o) <= 120]
        if cand:
            _, o = min(cand)
            left, right = self._turn(o)
            return Action(left=left, right=right, forward=abs(o) < 35, status="going around an obstacle")
        best = max(range(len(OFFSETS)), key=lambda i: (free[i], -abs(OFFSETS[i])))
        o = OFFSETS[best]
        left, right = self._turn(o, 5.0)
        return Action(left=left, right=right, status="boxed in: turning to the open side")

    def _recover(self, now, free):
        self.recoveries += 1
        self._anchor, self._anchor_t = None, now
        if self.recoveries > MAX_RECOVERIES:
            return Action(status="stuck", event="stuck %d times" % self.recoveries, give_up=True)
        side = self._flip
        if free is not None:
            left_room = max(free[i] for i, o in enumerate(OFFSETS) if 20 <= o <= 120)
            right_room = max(free[i] for i, o in enumerate(OFFSETS) if -120 <= o <= -20)
            side = 1 if left_room >= right_room else -1
        else:
            self._flip = -self._flip
        self._maneuver = ("back", now + 0.7, side)
        return Action(reverse=True, left=side > 0, right=side < 0, status="stuck: backing out", event="stuck, recovery %d" % self.recoveries)
