"""Decides when a human has grabbed the controls. The bot's own held controls are excluded.
Only real movement input counts (keyboard movement keys, the on-screen thumb stick, or another source setting a movement control):
touches and mouse presses do not, because on a touch screen they are constant and the game has no click-to-walk."""
CONTROLS = ("forward", "reverse", "turnLeft", "turnRight", "jump")


class HumanGuard:
    def __init__(self, is_set, physical_down):
        self.is_set = is_set              # name -> bool, aggregate input state
        self.physical_down = physical_down  # () -> bool, a movement key or the thumb stick is in use
        self.reason = ""                  # what the last positive answer was based on

    def human_active(self, bot_held):
        if self.physical_down():
            self.reason = "physical"
            return True
        for c in CONTROLS:
            if self.is_set(c) and c not in bot_held:
                self.reason = "control " + c
                return True
        return False
