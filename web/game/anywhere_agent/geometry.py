"""Pure steering math. Avatar-local frame: +x right, +y forward; positive heading error = turn left (Panda's +H)."""
import math


def wrap180(angle):
    return (angle + 180.0) % 360.0 - 180.0


def heading_error(rel_x, rel_y):
    """Degrees the avatar must turn to face (rel_x, rel_y); positive = left."""
    return math.degrees(math.atan2(-rel_x, rel_y))


def steer(rel_x, rel_y, arrive=1.5, deadband=8.0, turn_only_above=40.0):
    """Decide which controls to hold this tick to approach a point in the avatar's frame."""
    dist = math.hypot(rel_x, rel_y)
    err = heading_error(rel_x, rel_y)
    if dist <= arrive:
        return {"arrived": True, "dist": dist, "err": err, "forward": False, "left": False, "right": False}
    left = err > deadband
    right = err < -deadband
    forward = abs(err) < turn_only_above
    return {"arrived": False, "dist": dist, "err": err, "forward": forward, "left": left, "right": right}
