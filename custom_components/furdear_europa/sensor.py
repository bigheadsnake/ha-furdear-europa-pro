"""Current tray, SD status, and the observed smart-feeding plan."""

from homeassistant.components.sensor import SensorEntity

from .entity import FeederEntity
from .meal_plan import decode_meal_plan

SD_STATUS = {1: "正常", 2: "异常", 3: "空间不足", 4: "格式化中", 5: "无存储卡"}


async def async_setup_entry(hass, entry, async_add_entities):
    coordinator = entry.runtime_data
    async_add_entities([
        Tray(coordinator, "current_tray", "到位盘", "170", "mdi:tray"),
        Storage(coordinator, "sd_status", "存储卡状态", "110", "mdi:micro-sd"),
        MealPlan(coordinator, "meal_plan", "智能喂食计划", "223", "mdi:calendar-clock"),
    ])


class Tray(FeederEntity, SensorEntity):
    @property
    def native_value(self):
        return f"{self.value} 号盘" if self.value is not None else None


class Storage(FeederEntity, SensorEntity):
    @property
    def native_value(self):
        return SD_STATUS.get(self.value, "未知")


class MealPlan(FeederEntity, SensorEntity):
    @property
    def available(self):
        return bool(self._plan) or self.coordinator.last_update_success

    @property
    def _plan(self):
        return (self.coordinator.data or {}).get("meal_plan")

    @property
    def native_value(self):
        if self.coordinator.data.get("meal_plan_format_unknown"):
            return "收到其他格式"
        if not self._plan:
            return "等待设备上报"
        return f"{len(decode_meal_plan(self._plan['payload']))} 条计划"

    @property
    def extra_state_attributes(self):
        if not self._plan:
            return {}
        return {
            "plans": decode_meal_plan(self._plan["payload"]),
            "last_synced": self._plan.get("received_at"),
        }
