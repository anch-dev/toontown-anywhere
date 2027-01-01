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
MAX_EXPANSIONS = 3000
WEIGHT = 1.6         # weighted A*: a little greedier than optimal, far fewer nodes in big open areas
PAD = 70             # cells of search window beyond the start/goal box (detours around whole buildings and fences)
SEALED_AFTER = 6.0   # seconds of 'no route' answers before a target is called walled in
_NEIGH = [(1, 0, 1.0), (-1, 0, 1.0), (0, 1, 1.0), (0, -1, 1.0), (1, 1, 1.414), (1, -1, 1.414), (-1, 1, 1.414), (-1, -1, 1.414)]


class Action:
    __slots__ = ("left", "right", "forward", "reverse", "status", "event", "give_up", "err")

    def __init__(self, left=False, right=False, forward=False, reverse=False, status="", event=None, give_up=False, err=None):
        self.left, self.right, self.forward, self.reverse = left, right, forward, reverse
        self.status, self.event, self.give_up = status, event, give_up
        self.err = err        # degrees still to turn toward the chosen direction (+ left); None for manoeuvres that bring their own controls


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

    def reset(self, keep_map=False):
        if not keep_map or not hasattr(self, "walls"):
            self.walls = set()
            self.seen = set()
            self.near1 = set()
            self.near2 = set()
            self._last_pos = None
        self._anchor = None
        self._anchor_t = 0.0
        self._maneuver = None
        self.recoveries = 0
        self._best = None
        self._best_t = 0.0
        self._cells = set()
        self._t0 = None
        self._path = None
        self._path_i = 0
        self._path_t = -99.0
        self._nopath = 0
        self._nopath_t = None
        self._flip = 1
        self.side = 0
        self._avoid_side = 0
        self._avoid_until = 0.0
        self._off_f = None
        self._off_t = 0.0
        self._danger = set()
        self._avoid_key = None
        self._boxed_t = None
        self._boxed_last = 0.0
        self._push_until = 0.0
        self._near_best = None
        self._near_t = 0.0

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
                w = _cell(pos[0] + dx * (d + 0.2), pos[1] + dy * (d + 0.2))
                if w not in self.walls:
                    self.walls.add(w)
                    for i in range(-2, 3):
                        for j in range(-2, 3):
                            c = (w[0] + i, w[1] + j)
                            (self.near1 if max(abs(i), abs(j)) <= 1 else self.near2).add(c)
        self.walls.discard(_cell(pos[0], pos[1]))

    def _set_avoid(self, avoid):
        key = tuple((round(x), round(y), round(r)) for x, y, r in avoid)
        if key == self._avoid_key:
            return
        self._avoid_key = key
        danger = set()
        for x, y, r in avoid:
            r += 1.5                                        # margin: the grid rounds, and a turning toon cuts corners a little
            cx, cy = _cell(x, y)
            span = int(math.ceil(r / CELL))
            for i in range(-span, span + 1):
                for j in range(-span, span + 1):
                    if math.hypot(i, j) * CELL <= r:
                        danger.add((cx + i, cy + j))
        self._danger = danger
        self._path_t = -99.0                               # re-plan with the new zones

    def _plan(self, start, goal, radius=2.0):
        """A* over the learned map; unexplored cells count as open.
        Returns (path, status): status is "ok", "partial" (search budget ran out: path leads to the closest point reached) or "sealed"
        (the whole reachable area was searched and the goal is not in it). The route ends once it is within `radius` of the goal, and
        walls within a little more than that of the goal are ignored: tunnel mouths, doors and NPCs sit inside or against solid
        geometry, so the goal point itself is often 'walled in'."""
        sc, gc = _cell(*start), _cell(*goal)
        x0, x1 = min(sc[0], gc[0]) - PAD, max(sc[0], gc[0]) + PAD
        y0, y1 = min(sc[1], gc[1]) - PAD, max(sc[1], gc[1]) + PAD
        reach = radius + 1.5
        span = int(math.ceil(reach / CELL))
        near_goal = {(gc[0] + i, gc[1] + j) for i in range(-span, span + 1) for j in range(-span, span + 1)
                     if math.hypot(i, j) * CELL <= reach}
        done_r = max(radius - 0.7, 1.0)
        walls = self.walls
        sticky = set(self._path) if self._path else ()          # keep to the route already being followed: no flipping between two equal ways round

        def passable(c):
            return c in near_goal or c not in walls

        near1, near2, danger = self.near1, self.near2, self._danger

        def penalty(c):
            # keep clear of walls: cells beside a known wall cost more, cells two away a little more, but all stay usable (doorways).
            # Trigger zones (doors, tunnel mouths, NPCs) cost a lot: walking into one enters the building / tunnel / dialogue.
            return (12.0 if c in danger else 0.0) + (2.0 if c in near1 else (0.7 if c in near2 else 0.0))

        def h(c):
            return math.hypot(c[0] - gc[0], c[1] - gc[1]) * WEIGHT

        openq = [(h(sc), 0.0, sc)]
        g = {sc: 0.0}
        came = {}
        n = 0
        best = (h(sc), sc)
        clipped = False
        while openq:
            _, gcost, cur = heapq.heappop(openq)
            if gcost > g.get(cur, 1e18):
                continue
            n += 1
            hc = h(cur)
            if hc < best[0]:
                best = (hc, cur)
            if cur == gc or math.hypot(cur[0] - gc[0], cur[1] - gc[1]) * CELL <= done_r:
                return self._unwind(came, cur), "ok"
            if n >= MAX_EXPANSIONS:
                break
            for di, dj, w in _NEIGH:
                nb = (cur[0] + di, cur[1] + dj)
                if not (x0 <= nb[0] <= x1 and y0 <= nb[1] <= y1):
                    clipped = True
                    continue
                if not passable(nb):
                    continue
                if di and dj and not (passable((cur[0] + di, cur[1])) and passable((cur[0], cur[1] + dj))):
                    continue                                    # no squeezing diagonally between two wall corners
                ng = gcost + w * (1.0 if nb in self.seen else 1.1) * (0.75 if nb in sticky else 1.0) + penalty(nb)
                if ng < g.get(nb, 1e18):
                    g[nb] = ng
                    came[nb] = cur
                    heapq.heappush(openq, (ng + h(nb), ng, nb))
        if n >= MAX_EXPANSIONS or clipped:
            # not proven sealed: head for the closest point reached and keep exploring from there
            return (self._unwind(came, best[1]) if best[1] != sc else None), "partial"
        return None, "sealed"

    @staticmethod
    def _unwind(came, cur):
        path = [cur]
        while cur in came:
            cur = came[cur]
            path.append(cur)
        path.reverse()
        return path

    def _line_free(self, a, b):
        dist = math.dist(a, b)
        steps = max(1, int(dist / (CELL * 0.5)))
        for i in range(1, steps + 1):
            t = i / steps
            c = _cell(a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)
            if c in self.walls or c in self._danger:
                return False
        return True

    def _waypoint(self, pos, goal):
        path = self._path
        if not path:
            return goal
        # where along the route the toon is now: the nearest route cell, searched near the previous position on the route
        lo = max(0, self._path_i - 4)
        hi = min(len(path), self._path_i + 30)
        i0 = min(range(lo, hi), key=lambda i: math.dist(pos, _centre(path[i])))
        self._path_i = i0
        best = None
        for c in path[i0:]:
            p = _centre(c)
            d = math.dist(pos, p)
            if d > 14.0:
                break
            if d >= 2.5 and self._line_free(pos, p):
                best = p
        if best is not None:
            return best
        ahead = path[min(i0 + 3, len(path) - 1)]
        return _centre(ahead)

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

    def _smooth(self, off, now):
        """Low-pass the bearing to the waypoint so a corner or a re-plan does not make the heading target flicker left and right.
        Large changes (a real corner, a new waypoint far to one side) pass straight through."""
        if self._off_f is None or now - self._off_t > 0.6 or abs(off - self._off_f) > 35.0:
            self._off_f = off
        else:
            self._off_f += (off - self._off_f) * 0.45
        self._off_t = now
        return self._off_f

    @staticmethod
    def _turn(off, deadband=7.0):
        return off > deadband, off < -deadband

    # ---- main entry ----
    def decide(self, goal, pos, heading, free, goal_radius=2.0, avoid=()):
        """`avoid`: [(x, y, r)] trigger zones (doors, tunnel mouths, NPCs) that must not be walked into; the route detours around them."""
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

        if self._last_pos is not None and math.dist(pos, self._last_pos) > 40.0:
            self.walls, self.seen, self.near1, self.near2 = set(), set(), set(), set()   # a tunnel or teleport: the old map no longer applies
            self._path_t = -99.0
        self._last_pos = pos
        if len(self.walls) > 6000:
            self.walls, self.seen, self.near1, self.near2 = set(), set(), set(), set()
        # near the target but no longer getting closer (a solid NPC, a door in a wall): say so quickly instead of circling it
        if self._near_best is None or dist < self._near_best - 0.4:
            self._near_best, self._near_t = dist, now
        elif dist <= goal_radius * 2.5 and now - self._near_t > 6.0:
            return Action(status="as close as the walls allow", event="close enough (%.1f m from the target)" % dist, give_up=True)
        self._set_avoid(avoid)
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
            return Action(left=left, right=right, forward=abs(off) < 40, status="walking (no obstacle probe)", err=off)

        if now - self._path_t > REPLAN_EVERY:
            self._path_t = now
            self._path, verdict = self._plan(pos, goal, goal_radius)
            self._path_i = 0
            if verdict == "sealed":
                self._nopath += 1
                if self._nopath_t is None:
                    self._nopath_t = now
            else:
                self._nopath, self._nopath_t = 0, None
        if self._path is None and self._nopath >= 4 and self._nopath_t is not None and now - self._nopath_t >= SEALED_AFTER:
            return Action(status="no route", event="the target is walled in as far as I can tell", give_up=True)

        wp = self._waypoint(pos, goal)
        if now < self._push_until:
            px, py = _to_rel(pos, heading, *wp)
            off = geometry.heading_error(px, py)
            left, right = self._turn(off)
            return Action(left=left, right=right, forward=abs(off) < 40, status="pushing through", err=off)
        rx, ry = _to_rel(pos, heading, *wp)
        off = self._smooth(geometry.heading_error(rx, ry), now)
        wp_dist = math.hypot(rx, ry)
        need = max(0.8, min(wp_dist - 0.4, CLEAR))
        if self._free_at(free, off) >= need:
            left, right = self._turn(off)
            return Action(left=left, right=right, forward=abs(off) < 40, status="walking", err=off)

        # the way to the waypoint is physically blocked right now: take the best free direction nearby
        cand = [(abs(geometry.wrap180(o - off)), o) for o, f in zip(OFFSETS, free) if f >= need and abs(o) <= 120]
        if cand and self._avoid_side and now < self._avoid_until:
            same = [(c, o) for c, o in cand if o * self._avoid_side > 0 or abs(o) <= 12]
            cand = same or cand                              # keep going the same way round: no zig-zag at a corner
        if cand:
            _, o = min(cand)
            if o and (not self._avoid_side or now >= self._avoid_until):
                self._avoid_side = 1 if o > 0 else -1
            if o:
                self._avoid_until = now + 1.8
            left, right = self._turn(o)
            return Action(left=left, right=right, forward=abs(o) < 35, status="going around an obstacle", err=o)
        # boxed in. If turning has not opened a way for a moment, the probe is being fooled (standing inside a barrier, as on a fishing
        # pier): walk at the target anyway; a real wall then shows up as "not moving" and gets the usual recovery.
        if self._boxed_t is None or now - self._boxed_last > 0.6:
            self._boxed_t = now
        self._boxed_last = now
        if now - self._boxed_t > 1.5:
            self._push_until, self._boxed_t = now + 2.5, None
        if now < self._push_until:
            left, right = self._turn(off)
            return Action(left=left, right=right, forward=abs(off) < 40, status="pushing through", err=off)
        best = max(range(len(OFFSETS)), key=lambda i: (free[i], -abs(OFFSETS[i])))
        o = OFFSETS[best]
        self._avoid_side, self._avoid_until = (1 if o >= 0 else -1), now + 2.5
        left, right = self._turn(o, 5.0)
        return Action(left=left, right=right, status="boxed in: turning to the open side", err=o)

    def note_motion(self, moving, pos):
        """Called every frame with whether forward/reverse is actually held. Turning on the spot is not 'stuck'."""
        if not moving:
            self._anchor, self._anchor_t = (pos[0], pos[1]), self.clock()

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
