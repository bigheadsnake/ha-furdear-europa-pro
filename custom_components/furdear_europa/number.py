"""Set the camera speaker volume."""

from homeassistant.components.number import NumberEntity, NumberMode

from .entity import FeederEntity


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([
        CameraVolume(entry.runtime_data, "camera_volume", "摄像头音量", "240", "mdi:volume-high"),
    ])


class CameraVolume(FeederEntity, NumberEntity):
    _attr_native_min_value = 0
    _attr_native_max_value = 100
    _attr_native_step = 1
    _attr_mode = NumberMode.SLIDER

    @property
    def native_value(self):
        return self.value

    async def async_set_native_value(self, value):
        await self.coordinator.async_set_dp(self.dp, int(value))
