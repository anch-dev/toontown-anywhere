"""Exactly where a cast lands. Pure maths copied from DistributedFishingSpot.moveBobTask / enterLocalCasting:

The bob leaves the pole 3 units ahead of the pier's aiming node and 8.5 up, flies with speed power*25 at power*30 degrees under 32.2 gravity,
and stops when it drops below the water. A fish only bites if the bob is within that shadow's small radius, so the offset and the time the
line is in the air (during which the shadow keeps swimming) both matter."""
import math

V_MAX, ANGLE_MAX, GRAVITY = 25.0, 30.0, 32.2
BOB_FORWARD, BOB_HEIGHT = 3.0, 8.5


def flight(power, water=0.0):
    """-> (horizontal distance from the aiming node to where the bob lands, seconds in flight)."""
    v, a = power * V_MAX, math.radians(power * ANGLE_MAX)
    vz = v * math.sin(a)
    t = (vz + math.sqrt(vz * vz + 2 * GRAVITY * max(0.1, BOB_HEIGHT - water))) / GRAVITY
    return BOB_FORWARD + v * math.cos(a) * t, t


def solve_power(distance, water=0.0):
    """Power in [0, 1] whose cast lands at `distance` (clamped to what the pole can reach)."""
    lo, hi = 0.0, 1.0
    for _ in range(30):
        mid = (lo + hi) / 2
        if flight(mid, water)[0] < distance:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def reach(water=0.0):
    return flight(1.0, water)[0]


def time_to_land(power, water=0.0):
    """Seconds from releasing the cast to the bob hitting the water: the wind-up (enterLocalCasting) plus the flight."""
    return 0.2 + 0.3 * power + flight(power, water)[1]


def aim(origin, position_at, water=0.0):
    """origin (x, y) of the aiming node; position_at(seconds_ahead) -> (x, y) of a shadow then.
    -> (power, dx, dy, lead, drift) aimed at where the shadow will be when the bob lands; drift is how far it moves in the next second."""
    lead = 1.4
    for _ in range(3):
        x, y = position_at(lead)
        power = solve_power(math.hypot(x - origin[0], y - origin[1]), water)
        lead = time_to_land(power, water)
    x, y = position_at(lead)
    x2, y2 = position_at(lead + 1.0)
    return power, x - origin[0], y - origin[1], lead, math.hypot(x2 - x, y2 - y)
