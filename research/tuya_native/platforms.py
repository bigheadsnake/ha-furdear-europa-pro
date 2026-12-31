"""Exercise proposed Core descriptions only inside an isolated HA test process."""

from contextlib import ExitStack, contextmanager
from functools import wraps
from unittest.mock import patch

from homeassistant.components.tuya import binary_sensor, sensor

CATEGORY = "cwwsq"
BINARY = {
    "manu_feed": "Feeding lid",
    "manu_hot": "Manual heating",
    "manu_cool": "Cooling",
    "feed_status": "Feeding status",
}
SENSORS = {
    "palte_num": "Tray number",
    "feed_mode": "Feeding mode",
    "cur_palte_num": "Outlet tray",
    "ctrl_rotate_plate_num": "Target tray",
}


def _for_product(original, product_id, extra_codes):
    """Do not give an unrelated feeder the Europa interpretation of a shared code."""
    @wraps(original)
    def lookup(device, dpcode, *args, **kwargs):
        if (
            device.category == CATEGORY
            and dpcode in extra_codes
            and device.product_id != product_id
        ):
            return None
        return original(device, dpcode, *args, **kwargs)

    return lookup


@contextmanager
def proposed_platforms(product_id):
    """Simulate changes to two HA tables. Restore all globals on exit."""
    with ExitStack() as stack:
        for module, table, description, codes in (
            (binary_sensor, binary_sensor.BINARY_SENSORS,
             binary_sensor.TuyaBinarySensorEntityDescription, BINARY),
            (sensor, sensor.SENSORS, sensor.TuyaSensorEntityDescription, SENSORS),
        ):
            assert not any(item.key in codes for item in table[CATEGORY])
            additions = tuple(description(key=k, name=v) for k, v in codes.items())
            stack.enter_context(patch.dict(table, {CATEGORY: table[CATEGORY] + additions}))
            lookup = _for_product(module.get_default_definition, product_id, codes)
            stack.enter_context(patch.object(module, "get_default_definition", lookup))
        yield
