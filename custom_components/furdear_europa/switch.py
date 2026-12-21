"""Boolean controls exposed in the feeder and camera panel."""

from homeassistant.components.switch import SwitchEntity

from .entity import FeederEntity

SWITCHES = (
    ("cooling", "制冷开关", "173", "mdi:snowflake"),
    ("heating", "手动加热", "164", "mdi:fire"),
    ("feeding_lid", "电子盖", "155", "mdi:tray"),
    ("camera_flip", "画面翻转", "103", "mdi:flip-vertical"),
    ("camera_watermark", "时间水印", "104", "mdi:clock-outline"),
    ("camera_privacy", "摄像头隐私模式", "105", "mdi:shield-eye-outline"),
    ("motion_detection", "移动侦测", "134", "mdi:motion-sensor"),
    ("sd_recording", "SD 卡录像设置", "150", "mdi:micro-sd"),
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
