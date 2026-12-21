"""Report lid and tray states as separate entities."""

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity

from .entity import FeederEntity


async def async_setup_entry(hass, entry, async_add_entities):
    coordinator = entry.runtime_data
    async_add_entities([
        LidState(coordinator, "lid_open", "电子盖状态", "155", "mdi:tray"),
        TrayMoving(coordinator, "tray_moving", "转盘未到位", "170", "mdi:rotate-right"),
    ])


class LidState(FeederEntity, BinarySensorEntity):
    _attr_device_class = BinarySensorDeviceClass.OPENING

    @property
    def is_on(self):
        return self.value


class TrayMoving(FeederEntity, BinarySensorEntity):
    @property
    def is_on(self):
        return str(self.value) != self.coordinator.data.get("185")
