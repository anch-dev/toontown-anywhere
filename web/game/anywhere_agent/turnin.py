"""Which NPC can accept a task. Mirrors toontown.quest.Quests / toontown.toon.NPCToons constants (verified against the game source:
npcMatches() accepts an exact NPC id, Any, ToonHQ with an HQ officer, and ToonTailor with a tailor)."""
ANY, TAILOR, HQ = 1, 999, 1000            # Quests.Any, Quests.ToonTailor, Quests.ToonHQ
NPC_REGULAR, NPC_CLERK, NPC_TAILOR, NPC_HQ = 0, 1, 2, 3   # NPCToons.NPC_* (the clerk is the Gag Shop clerk)


def special_kind(to_npc):
    """'hq' / 'tailor' / 'any' for the non-NPC turn-in targets, else None (a normal NPC id)."""
    return {HQ: "hq", TAILOR: "tailor", ANY: "any"}.get(to_npc)


def wanted_type(kind):
    """NPC type that serves `kind` (None for 'any')."""
    return {"hq": NPC_HQ, "tailor": NPC_TAILOR, "clerk": NPC_CLERK}.get(kind)


def matches(kind, npc_type):
    if kind == "any":
        return npc_type in (NPC_REGULAR, NPC_HQ)
    return wanted_type(kind) is not None and npc_type == wanted_type(kind)
