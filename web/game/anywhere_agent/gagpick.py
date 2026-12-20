"""Choosing the gag for each battle round. Pure logic: the caller supplies the Cogs, the gags in stock (with real damage and accuracy
from the game's own tables for this toon's experience) and the player's preferences.

Strategies
 * efficient (default): the cheapest gag that is expected to finish the target (or the most Cogs, for group gags). Cost is the gag's
   level divided by its accuracy, so a 75%-accurate birthday cake beats a 50%-accurate drop of the same price, and a wedding cake is
   never spent on a Cog a birthday cake would defeat. Top-level (uber) gags are kept in reserve unless nothing else can do the job.
 * strongest: the highest-damage gag every round.
 * train: use the track the player wants to build. Experience is (level + 1) per hit, so it picks the highest level of that track that
   does not waste more than `overkill_cap` times the target's remaining health, and falls back to efficient when the track is out.
Tracks are the game's indices: 3 sound, 4 throw, 5 squirt, 6 drop (toon-up 0, trap 1 and lure 2 are never used for attacking here)."""
from collections import namedtuple

Gag = namedtuple("Gag", "track level count damage accuracy group")
Choice = namedtuple("Choice", "track level target reason")

SOUND, THROW, SQUIRT, DROP = 3, 4, 5, 6
ATTACK_TRACKS = (THROW, SQUIRT, DROP, SOUND)
UBER_LEVEL = 6
MODES = ("efficient", "strongest", "train")


class GagPrefs:
    """What the player wants. Serialisable so it survives restarts."""
    def __init__(self, mode="efficient", order=ATTACK_TRACKS, enabled=ATTACK_TRACKS, train=None, reserve_uber=True, overkill_cap=2.0):
        self.mode = mode if mode in MODES else "efficient"
        self.order = tuple(t for t in order if t in ATTACK_TRACKS) or ATTACK_TRACKS
        self.enabled = frozenset(t for t in enabled if t in ATTACK_TRACKS) or frozenset(ATTACK_TRACKS)
        self.train = train if train in ATTACK_TRACKS else None
        self.reserve_uber = bool(reserve_uber)
        self.overkill_cap = float(overkill_cap)

    def to_dict(self):
        return {"mode": self.mode, "order": list(self.order), "enabled": sorted(self.enabled), "train": self.train,
                "reserve_uber": self.reserve_uber, "overkill_cap": self.overkill_cap}

    @classmethod
    def from_dict(cls, d):
        d = d or {}
        try:
            return cls(d.get("mode", "efficient"), d.get("order", ATTACK_TRACKS), d.get("enabled", ATTACK_TRACKS), d.get("train"),
                       d.get("reserve_uber", True), d.get("overkill_cap", 2.0))
        except Exception:
            return cls()

    def rank(self, track):
        return self.order.index(track) if track in self.order else len(self.order)


def _cost(g, prefs):
    """Expected price of one successful use: level / accuracy, nudged by how much the player likes the track."""
    acc = max(g.accuracy, 20) / 100.0
    return (g.level + 1) / (acc ** 0.5) * (1.0 + 0.2 * prefs.rank(g.track))


def _value(g, cogs, target):
    """(kills, damage that actually lands) if the gag connects."""
    if g.group:
        kills = sum(1 for c in cogs if g.damage >= c["hp"])
        return kills, sum(min(g.damage, c["hp"]) for c in cogs)
    hp = cogs[target]["hp"]
    return (1 if g.damage >= hp else 0), min(g.damage, hp)


def choose(cogs, gags, prefs=None, name=lambda t, l: "track %d level %d" % (t, l)):
    """cogs: [{'hp': int, ...}] in the battle's order (dead ones may be present with hp <= 0). Returns Choice or None."""
    prefs = prefs or GagPrefs()
    alive = [i for i, c in enumerate(cogs) if c.get("hp", 1) > 0]
    if not alive:
        return None
    live = [dict(cogs[i], _i=i) for i in alive]            # re-indexed view so group maths ignores the dead
    pool = [g for g in gags if g.count > 0 and g.track in prefs.enabled and g.damage > 0]
    if not pool:
        return None
    target = min(range(len(live)), key=lambda k: live[k]["hp"])      # finish the weakest first
    hp_t = live[target]["hp"]

    def pick(g, why):
        return Choice(g.track, g.level, None if g.group else live[target]["_i"], why)

    kept_back = []
    if prefs.reserve_uber:
        normal = [g for g in pool if g.level < UBER_LEVEL]
        if normal:
            best_normal = max(_value(g, live, target)[0:2] for g in normal)
            need_uber = best_normal[0] == 0 and any(_value(g, live, target)[0] > 0 for g in pool if g.level >= UBER_LEVEL)
            if not need_uber:
                kept_back = [g for g in pool if g.level >= UBER_LEVEL]
                pool = normal

    if prefs.mode == "strongest":
        g = max(pool, key=lambda g: (_value(g, live, target)[1], g.damage))
        return pick(g, "strongest: %s does %d" % (name(g.track, g.level), g.damage))

    if prefs.mode == "train" and prefs.train is not None:
        mine = [g for g in pool if g.track == prefs.train]
        if mine:
            ok = [g for g in mine if g.damage <= prefs.overkill_cap * hp_t]
            if ok:
                g = max(ok, key=lambda g: g.level)
                return pick(g, "training %s: %s (%d dmg, cog %d hp)" % (name(prefs.train, 0).split()[0], name(g.track, g.level), g.damage, hp_t))
            g = min(mine, key=lambda g: g.level)
            return pick(g, "training: only %s left in the track" % name(g.track, g.level))

    scored = [(g, _value(g, live, target)) for g in pool]
    best_kills = max(v[0] for _, v in scored)
    if best_kills > 0:
        killers = [(g, v) for g, v in scored if v[0] == best_kills]
        g, v = min(killers, key=lambda gv: (_cost(gv[0], prefs), gv[0].level))
        why = "%s %s (%d dmg vs %d hp)" % ("kills" if best_kills == 1 else "kills %d" % best_kills, name(g.track, g.level), g.damage, hp_t)
        if len(killers) < len(scored):
            skipped = [x for x, _ in scored if x.level > g.level and x.damage > g.damage]
            if skipped:
                why += "; saved %s" % name(max(skipped, key=lambda s: s.level).track, max(skipped, key=lambda s: s.level).level)
        if kept_back:
            why += "; %s kept in reserve" % name(kept_back[0].track, kept_back[0].level)
        return pick(g, why)
    # nothing finishes anything this round: land the most damage, but do not burn a pricier gag for a marginal gain
    best_dmg = max(v[1] for _, v in scored)
    near = [(g, v) for g, v in scored if v[1] >= 0.85 * best_dmg]
    g, v = min(near, key=lambda gv: (_cost(gv[0], prefs), gv[0].level))
    return pick(g, "no gag finishes it: %s lands %d of %d hp" % (name(g.track, g.level), v[1], hp_t))
