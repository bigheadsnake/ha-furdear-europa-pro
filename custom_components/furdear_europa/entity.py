"""Entities backed by Europa Pro LAN data points."""

from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import device_info


class FeederEntity(CoordinatorEntity):
    """Track availability from the latest LAN snapshot."""

    def __init__(self, coordinator, key, name, dp, icon):
        super().__init__(coordinator)
        self.dp = dp
        self._attr_unique_id = f"{coordinator.device_id}_{key}"
        self._key = key
        self._attr_name = name
        self._attr_icon = icon
        self._attr_device_info = device_info(coordinator.device_id)

    @property
    def suggested_object_id(self):
        """Use a stable suffix regardless of the display language."""
        return self._key

    @property
    def available(self):
        return super().available and self.dp in self.coordinator.data

    @property
    def value(self):
        return self.coordinator.data.get(self.dp)
