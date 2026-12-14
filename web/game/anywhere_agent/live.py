"""Adapter onto the running Open Toontown client. Best-effort everywhere: a missing attribute returns a default
and never raises into the game loop. Panda3D / game imports are lazy so the pure modules stay testable."""
import builtins

BOT_SRC = "anywhere-agent"


def _input_state():
    """The game's global InputState instance (imported lazily: a fresh import at startup trips a circular import in the web build)."""
    st = getattr(builtins, "inputState", None)
    if st is not None:
        return st
    from direct.showbase.InputStateGlobal import inputState
    return inputState


def _g(obj, name, default=None):
    try:
        return getattr(obj, name)
    except Exception:
        return default


class World:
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
        p = o.getPos(builtins.render)
        return (p[0], p[1], p[2])

    # ---- input ----
    def input_set(self, name, on):
        _input_state().set(name, on, inputSource=BOT_SRC)

    def input_is_set(self, name):
        return bool(_input_state().isSet(name))

    def physical_down(self):
        """Any real key, mouse button or on-screen thumb stick in use (the web client's touch controls bypass inputState)."""
        try:
            import webui_core as wc  # present in the Toontown: Anywhere web client only
            if any(abs(v) > 0.05 for v in wc._analog) or any(wc._dirs.values()):
                return True
        except Exception:
            pass
        try:
            from panda3d.core import KeyboardButton, MouseButton
            mw = builtins.base.mouseWatcherNode
            btns = [KeyboardButton.up(), KeyboardButton.down(), KeyboardButton.left(), KeyboardButton.right(),
                    KeyboardButton.control(), KeyboardButton.space(), MouseButton.one(), MouseButton.three()]
            for ch in "wasd":
                btns.append(KeyboardButton.ascii_key(ch))
            return any(mw.is_button_down(b) for b in btns)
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
