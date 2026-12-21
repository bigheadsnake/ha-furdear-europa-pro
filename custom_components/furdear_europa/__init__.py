"""Local controls and on-demand Tuya video for the Europa Pro feeder."""

import asyncio
from datetime import datetime, timedelta, timezone
import logging
from time import monotonic
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.exceptions import ConfigEntryNotReady, HomeAssistantError
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
import tinytuya
from tinytuya import scanner
from tinytuya.core import command_types

from .meal_plan import decode_meal_plan

DOMAIN = "furdear_europa"
PRODUCT_ID = "wyrbgb458365ktpa"
PTZ_STEP_SECONDS = 0.55
DISCOVERY_SECONDS = 8
DISCOVERY_INTERVAL = 30
STATUS_KEYS = {"155", "170", "172", "173", "185"}
PLATFORMS = (
    Platform.BINARY_SENSOR, Platform.BUTTON, Platform.CAMERA, Platform.NUMBER,
    Platform.SELECT, Platform.SENSOR, Platform.SWITCH,
)
_LOGGER = logging.getLogger(__name__)


def matching_devices(hass):
    """Find the feeder in loaded Tuya entries without storing another credential."""
    return {
        device.id: (manager, device)
        for entry in hass.config_entries.async_loaded_entries("tuya")
        if (manager := entry.runtime_data.manager)
        for device in manager.device_map.values()
        if device.product_id == PRODUCT_ID
    }


def device_info(device_id):
    return DeviceInfo(
        identifiers={(DOMAIN, device_id)},
        manufacturer="Furdear",
        model="Europa Pro",
        name="Furdear Europa Pro",
    )


async def async_setup_entry(hass, entry):
    if not (pair := matching_devices(hass).get(entry.unique_id)):
        raise ConfigEntryNotReady("涂鸦集成尚未加载这台 Europa Pro")
    _, device = pair
    if not device.local_key:
        raise ConfigEntryNotReady("涂鸦集成尚未提供局域网连接信息")
    coordinator = FeederCoordinator(hass, entry, device.id, device.local_key)
    try:
        await coordinator.async_config_entry_first_refresh()
        entry.runtime_data = coordinator
        await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    except BaseException:
        await coordinator.async_close()
        raise
    return True


async def async_unload_entry(hass, entry):
    if not await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        return False
    await entry.runtime_data.async_close()
    return True


class FeederCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Serialize LAN access and keep the most recently observed plan packet."""

    def __init__(self, hass, entry: ConfigEntry, device_id: str, local_key: str):
        super().__init__(
            hass, _LOGGER, config_entry=entry, name=DOMAIN,
            update_interval=timedelta(seconds=2), always_update=False,
        )
        self.device_id = device_id
        self._lock = asyncio.Lock()
        self._plan = None
        self._plan_store = Store(hass, 1, f"{DOMAIN}.meal_plan.{entry.entry_id}")
        self._pending_plan = None
        self._plan_format_unknown = False
        self._entry = entry
        self._host = entry.data["host"]
        self._local_key = local_key
        self._next_discovery = 0.0
        self._lan = self._connect(self._host)

    def _connect(self, host):
        lan = tinytuya.Device(
            self.device_id, host, self._local_key,
            version=3.5, connection_timeout=1.5, persist=True,
        )
        lan.set_socketRetryLimit(1)
        lan.set_socketRetryDelay(0.15)
        return lan

    async def async_close(self):
        async with self._lock:
            await self.hass.async_add_executor_job(self._lan.close)

    async def _async_setup(self):
        stored = await self._plan_store.async_load()
        if isinstance(stored, dict) and decode_meal_plan(stored.get("payload")) is not None:
            self._plan = stored

    def _read_status(self):
        try:
            return self._query_status(self._lan)
        except UpdateFailed:
            if monotonic() < self._next_discovery:
                raise
            try:
                devices = scanner.devices(
                    scantime=DISCOVERY_SECONDS, color=False, poll=False,
                    byID=True, show_timer=False, wantids=[self.device_id], tuyadevices=[],
                )
            except OSError as err:
                raise UpdateFailed("无法监听喂食器的局域网广播") from err
            finally:
                self._next_discovery = monotonic() + DISCOVERY_INTERVAL

            host = devices.get(self.device_id, {}).get("ip")
            if not host or host == self._host:
                raise

        # Keep the last known address until the discovered device authenticates.
        candidate = self._connect(host)
        try:
            dps = self._query_status(candidate)
        except Exception:
            candidate.close()
            raise
        self._lan.close()
        self._lan = candidate
        self._host = host
        _LOGGER.info("Recovered feeder LAN connection")
        return dps

    def _query_status(self, lan):
        for _ in range(2):
            packet = lan.status()
            for _ in range(5):
                dps = (packet or {}).get("dps", {})
                self._remember_plan(dps)
                frames = lan.raw_recv
                if frames and frames[-1].cmd == command_types.DP_QUERY_NEW and STATUS_KEYS <= dps.keys():
                    return dps
                if not packet or "Err" in packet:
                    break
                # Read past unsolicited reports before sending another query.
                packet = lan.receive()
            lan.close()
        raise UpdateFailed("喂食器未返回完整的局域网状态")

    def _remember_plan(self, dps):
        if isinstance(dps.get("223"), str):
            self._pending_plan = dps["223"]
            self._pending_plan_at = datetime.now(timezone.utc).isoformat()

    async def _async_save_reported_plan(self):
        if self._pending_plan is None:
            return
        payload = self._pending_plan
        self._plan_format_unknown = decode_meal_plan(payload) is None
        if not self._plan_format_unknown:
            plan = {"payload": payload, "received_at": self._pending_plan_at}
            await self._plan_store.async_save(plan)
            self._plan = plan
        self._pending_plan = None

    def _snapshot(self, dps):
        return {**dps, "meal_plan": self._plan, "meal_plan_format_unknown": self._plan_format_unknown}

    async def _async_update_data(self):
        async with self._lock:
            try:
                dps = await self.hass.async_add_executor_job(self._read_status)
            finally:
                await self._async_save_reported_plan()
            if self._entry.data["host"] != self._host:
                self.hass.config_entries.async_update_entry(
                    self._entry, data={**self._entry.data, "host": self._host},
                )
            return self._snapshot(dps)

    async def async_set_dp(self, dp, value):
        """Send a single command after checking the current hardware state."""
        async with self._lock:
            status = await self.hass.async_add_executor_job(self._read_status)
            if status.get(dp) == value:
                self.async_set_updated_data(self._snapshot(status))
                return
            if dp in {"155", "164", "185"}:
                if status.get("172") != "0":
                    raise HomeAssistantError("请先切到手动模式")
            if dp == "185" or (dp in {"155", "164"} and value is True):
                if status.get("155") is not False:
                    raise HomeAssistantError("请先关闭电子盖")
                if str(status.get("170")) != status.get("185"):
                    raise HomeAssistantError("请等转盘到位后再操作")
            if dp == "172" and value == "1" and status.get("155") is not False:
                raise HomeAssistantError("请先关闭电子盖，再切到智能模式")
            await self._async_write_dp(dp, value)
            if dp == "172":
                # Read the mode on a fresh connection before publishing it to the dashboard.
                await self.hass.async_add_executor_job(self._lan.close)
                for delay in (0, 0.4, 0.8):
                    await asyncio.sleep(delay)
                    status = await self.hass.async_add_executor_job(self._read_status)
                    if status.get(dp) == value:
                        self.async_set_updated_data(self._snapshot(status))
                        return
                self.async_set_updated_data(self._snapshot(status))
                raise HomeAssistantError("喂食器尚未回报所选模式，请查看当前状态后再试")
        await self.async_request_refresh()

    async def _async_write_dp(self, dp, value, *, nowait=False):
        reply = await self.hass.async_add_executor_job(self._lan.set_value, dp, value, nowait)
        if reply and "Err" in reply:
            raise HomeAssistantError("喂食器未确认指令，请查看当前状态后再试")
        self._remember_plan((reply or {}).get("dps", {}))

    async def async_step_camera(self, direction):
        """Move briefly, then stop using the same serialized LAN connection."""
        async with self._lock:
            try:
                await self._async_write_dp("119", direction, nowait=True)
                await asyncio.sleep(PTZ_STEP_SECONDS)
            finally:
                await self._async_write_dp("116", True)
