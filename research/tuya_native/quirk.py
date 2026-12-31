"""Read-only Furdear Europa Pro mapping for tuya-device-handlers 0.0.31."""

from tuya_device_handlers import TUYA_QUIRKS_REGISTRY
from tuya_device_handlers.builder import DeviceQuirk
from tuya_device_handlers.const import DPMode

PRODUCT_ID = "wyrbgb458365ktpa"

# Keep Tuya's exact spelling, including "palte". Never add command functions.
(
    DeviceQuirk()
    .applies_to(product_id=PRODUCT_ID, manufacturer="Furdear", model="Europa Pro")
    .add_dpid_boolean(dpid=155, dpcode="manu_feed", dpmode=DPMode.READ)
    .add_dpid_boolean(dpid=164, dpcode="manu_hot", dpmode=DPMode.READ)
    .add_dpid_integer(
        dpid=170, dpcode="palte_num", dpmode=DPMode.READ,
        unit="", min=1, max=5, scale=0, step=1,
    )
    .add_dpid_enum(
        dpid=172, dpcode="feed_mode", dpmode=DPMode.READ, enum_range=["0", "1"],
    )
    .add_dpid_boolean(dpid=173, dpcode="manu_cool", dpmode=DPMode.READ)
    .add_dpid_boolean(dpid=174, dpcode="feed_status", dpmode=DPMode.READ)
    .add_dpid_enum(
        dpid=184, dpcode="cur_palte_num", dpmode=DPMode.READ,
        enum_range=["1", "2", "3", "4", "5"],
    )
    .add_dpid_enum(
        dpid=185, dpcode="ctrl_rotate_plate_num", dpmode=DPMode.READ,
        enum_range=["1", "2", "3", "4", "5"],
    )
    .register(TUYA_QUIRKS_REGISTRY)
)
