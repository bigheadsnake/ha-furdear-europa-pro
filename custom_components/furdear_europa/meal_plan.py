"""Decode the confirmed Europa Pro feeding-plan format."""

import base64
import binascii

RECORD_SIZE = 9
HEAT_MINUTES = {0x0A: 15, 0x19: 30}


def decode_meal_plan(payload):
    """Return all records from a recognized full report."""
    if not isinstance(payload, str):
        return None
    try:
        data = base64.b64decode(payload, validate=True)
    except (binascii.Error, ValueError):
        return None
    if not data or len(data) % RECORD_SIZE:
        return None

    meals = []
    for start in range(0, len(data), RECORD_SIZE):
        days, hour, minute, tray, window, heat, heat_time, enabled, _ = data[start:start + RECORD_SIZE]
        if (
            days > 0x7F or hour > 23 or minute > 59 or tray not in range(1, 6)
            or not 15 <= window <= 240 or heat not in (0, 1) or enabled not in (0, 1)
        ):
            return None
        meals.append({
            "time": f"{hour:02d}:{minute:02d}",
            "tray": tray,
            "window_minutes": window,
            "repeat": "每天" if days == 0x7F else None,
            "repeat_mask": days,
            "enabled": bool(enabled),
            # Report the plan bit, not heater activity or a household default.
            "heating_enabled": bool(heat),
            "heating_minutes": HEAT_MINUTES.get(heat_time),
        })
    return meals
