"""Pure view over avatar.quests: [questId, fromNpcId, toNpcId, rewardId, progress] rows."""
from collections import namedtuple

Entry = namedtuple("Entry", "quest_id from_npc to_npc reward_id progress")


def parse(raw_quests):
    out = []
    for row in raw_quests or []:
        try:
            if len(row) >= 5:
                out.append(Entry(*row[:5]))
        except (TypeError, ValueError):
            # Ignore transient/malformed distributed quest rows rather than
            # allowing one bad entry to stop the bot's frame task.
            continue
    return out


def next_goal(entries, is_complete):
    """Complete tasks are turned in first; otherwise the oldest open task is worked."""
    for e in entries:
        if is_complete(e):
            return ("turn_in", e.to_npc, e)
    if entries:
        return ("work", entries[0].to_npc, entries[0])
    return ("get_task", None, None)
