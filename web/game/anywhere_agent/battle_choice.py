"""Pure gag/target picking for TownBattle. Track ids match ToontownBattleGlobals (heal 0 ... drop 6)."""
THROW, SQUIRT, SOUND, DROP = 4, 5, 3, 6
DEFAULT_ORDER = (THROW, SQUIRT, DROP, SOUND)


def pick_attack(num_item, order=DEFAULT_ORDER, prefer="high", max_level=6):
    """num_item(track, level) -> count. Returns (track, level) or None."""
    levels = range(max_level, -1, -1) if prefer == "high" else range(0, max_level + 1)
    for track in order:
        for level in levels:
            if num_item(track, level) > 0:
                return track, level
    return None


def pick_target(cogs):
    """cogs: list of dicts with 'hp' (battle order). Lowest hp first; returns index or None."""
    live = [(c.get("hp", 9999), i) for i, c in enumerate(cogs) if c.get("hp", 1) > 0]
    return min(live)[1] if live else None
