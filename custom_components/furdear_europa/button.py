"""Step the camera motor left or right."""

from homeassistant.components.button import ButtonEntity

from .entity import FeederEntity


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([
        CameraStep(entry.runtime_data, "camera_left", "6", "mdi:arrow-left"),
        CameraStep(entry.runtime_data, "camera_right", "2", "mdi:arrow-right"),
        RefreshPlan(entry.runtime_data, "refresh_plan", "223", "mdi:calendar-sync"),
    ])


class CameraStep(FeederEntity, ButtonEntity):
    def __init__(self, coordinator, key, direction, icon):
        super().__init__(coordinator, key, "105", icon)
        self._direction = direction

    @property
    def available(self):
        return super().available and self.value is False

    async def async_press(self):
        await self.coordinator.async_step_camera(self._direction)


class RefreshPlan(FeederEntity, ButtonEntity):
    """Query the read-only cloud endpoint without touching the LAN device."""

    @property
    def available(self):
        return self.coordinator.cloud_enabled

    async def async_press(self):
        await self.coordinator.async_refresh_plan(manual=True)
