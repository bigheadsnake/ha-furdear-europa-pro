"""Tray and storage status, meal schedule and sync diagnostics."""

from datetime import datetime

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity

from .entity import FeederEntity
from .meal_plan import decode_meal_plan

TRAYS = {i: f"tray_{i}" for i in range(1, 6)}
SD_STATUS = {1: "normal", 2: "error", 3: "full", 4: "formatting", 5: "missing"}


async def async_setup_entry(hass, entry, async_add_entities):
    coordinator = entry.runtime_data
    async_add_entities([
        Tray(coordinator, "current_tray", "170", "mdi:tray"),
        Storage(coordinator, "sd_status", "110", "mdi:micro-sd"),
        MealPlan(coordinator, "meal_plan", "223", "mdi:calendar-clock"),
        PlanSource(coordinator, "plan_source", "223", "mdi:database-outline"),
        PlanTime(coordinator, "plan_time", "223", "mdi:clock-check-outline"),
    ])


class Tray(FeederEntity, SensorEntity):
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = list(TRAYS.values())

    @property
    def native_value(self):
        return TRAYS.get(self.value)


class Storage(FeederEntity, SensorEntity):
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = list(SD_STATUS.values())

    @property
    def native_value(self):
        return SD_STATUS.get(self.value)


class PlanEntity(FeederEntity, SensorEntity):
    @property
    def available(self):
        return True

    @property
    def _plan(self):
        return (self.coordinator.data or {}).get("meal_plan")


class MealPlan(PlanEntity):
    @property
    def native_value(self):
        if not self._plan:
            return None
        return len(decode_meal_plan(self._plan["payload"]))

    @property
    def extra_state_attributes(self):
        checked = self.coordinator.plan_checked_at
        return {
            "plans": decode_meal_plan(self._plan["payload"]) if self._plan else [],
            "last_synced": (self._plan or {}).get("received_at"),
            "source": (self._plan or {}).get("source", "lan" if self._plan else "none"),
            "sync_status": self.coordinator.plan_status,
            "last_cloud_check": checked.isoformat() if checked else None,
            "cloud_enabled": self.coordinator.cloud_enabled,
        }


class PlanSource(PlanEntity):
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = ["none", "cached", "lan", "shadow", "history"]

    @property
    def native_value(self):
        if self.coordinator.plan_from_cache:
            return "cached"
        return self._plan.get("source", "lan") if self._plan else "none"


class PlanTime(PlanEntity):
    _attr_device_class = SensorDeviceClass.TIMESTAMP

    @property
    def native_value(self):
        return datetime.fromisoformat(self._plan["received_at"]) if self._plan else None
