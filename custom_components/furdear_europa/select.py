"""Feed mode, tray selection, and camera settings."""

from homeassistant.components.select import SelectEntity
from homeassistant.exceptions import HomeAssistantError

from . import DOMAIN
from .entity import FeederEntity

OPTIONS = (
    ("feeding_mode", "172", "mdi:robot-outline", {"0": "manual", "1": "smart"}),
    ("target_tray", "185", "mdi:rotate-right", {str(i): f"tray_{i}" for i in range(1, 6)}),
    ("night_vision", "108", "mdi:weather-night", {"0": "auto", "1": "off", "2": "on"}),
    ("motion_sensitivity", "106", "mdi:motion-sensor", {"0": "low", "1": "medium", "2": "high"}),
    ("record_mode", "151", "mdi:record-rec", {"1": "event", "2": "continuous"}),
)


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities(FeederSelect(entry.runtime_data, *option) for option in OPTIONS)


class FeederSelect(FeederEntity, SelectEntity):
    def __init__(self, coordinator, key, dp, icon, mapping):
        super().__init__(coordinator, key, dp, icon)
        self._mapping = mapping
        self._attr_options = list(mapping.values())

    @property
    def current_option(self):
        return self._mapping.get(self.value)

    async def async_select_option(self, option):
        value = next((value for value, label in self._mapping.items() if label == option), None)
        if value is None:
            raise HomeAssistantError(translation_domain=DOMAIN, translation_key="option")
        await self.coordinator.async_set_dp(self.dp, value)
