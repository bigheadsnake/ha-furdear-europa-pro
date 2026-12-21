"""Feed mode, tray selection, and camera settings."""

from homeassistant.components.select import SelectEntity
from homeassistant.exceptions import HomeAssistantError

from .entity import FeederEntity

OPTIONS = (
    ("feeding_mode", "喂食模式", "172", "mdi:robot-outline", {"0": "手动", "1": "智能"}),
    ("target_tray", "目标盘", "185", "mdi:rotate-right", {str(i): f"{i} 号盘" for i in range(1, 6)}),
    ("night_vision", "红外夜视", "108", "mdi:weather-night", {"0": "自动", "1": "关闭", "2": "开启"}),
    ("motion_sensitivity", "移动侦测灵敏度", "106", "mdi:motion-sensor", {"0": "低", "1": "中", "2": "高"}),
    ("record_mode", "录像模式", "151", "mdi:record-rec", {"1": "事件录像", "2": "连续录像"}),
)


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities(FeederSelect(entry.runtime_data, *option) for option in OPTIONS)


class FeederSelect(FeederEntity, SelectEntity):
    def __init__(self, coordinator, key, name, dp, icon, mapping):
        super().__init__(coordinator, key, name, dp, icon)
        self._mapping = mapping
        self._attr_options = list(mapping.values())

    @property
    def current_option(self):
        return self._mapping.get(self.value)

    async def async_select_option(self, option):
        value = next((value for value, label in self._mapping.items() if label == option), None)
        if value is None:
            raise HomeAssistantError("未知选项")
        await self.coordinator.async_set_dp(self.dp, value)
