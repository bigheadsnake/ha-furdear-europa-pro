"""Boolean controls exposed in the feeder and camera panel."""

from homeassistant.components.switch import SwitchEntity

from .entity import FeederEntity

SWITCHES = (
    ("cooling", "173", "mdi:snowflake"),
    ("heating", "164", "mdi:fire"),
    ("feeding_lid", "155", "mdi:tray"),
    ("camera_flip", "103", "mdi:flip-vertical"),
    ("camera_watermark", "104", "mdi:clock-outline"),
    ("camera_privacy", "105", "mdi:shield-eye-outline"),
    ("motion_detection", "134", "mdi:motion-sensor"),
    ("sd_recording", "150", "mdi:micro-sd"),
)


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities(FeederSwitch(entry.runtime_data, *item) for item in SWITCHES)


class FeederSwitch(FeederEntity, SwitchEntity):
    @property
    def is_on(self):
        return self.value

    async def async_turn_on(self, **kwargs):
        await self.coordinator.async_set_dp(self.dp, True)

    async def async_turn_off(self, **kwargs):
        await self.coordinator.async_set_dp(self.dp, False)
