"""Decides when a human has grabbed the controls. The bot's own held controls are excluded."""
CONTROLS = ("forward", "reverse", "turnLeft", "turnRight", "jump")


class HumanGuard:
    def __init__(self, is_set, physical_down):
        self.is_set = is_set              # name -> bool, aggregate input state
        self.physical_down = physical_down  # () -> bool, any watched key/mouse button down

    def human_active(self, bot_held):
        if self.physical_down():
            return True
        return any(self.is_set(c) and c not in bot_held for c in CONTROLS)
