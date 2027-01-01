"""Local controls and on-demand Tuya video for the Europa Pro feeder."""

import asyncio
from datetime import datetime, timedelta, timezone
import logging
from time import monotonic
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
import tinytuya
from tinytuya.core import command_types

from .account import Account
from .cloud import PlanError, async_fetch_plan
from .discovery import (
    DOMAIN, MODEL, WATCH_ID, get_discovery, is_account, scan_addresses, start_discovery,
)
from .meal_plan import decode_meal_plan

CONFIG_SCHEMA = cv.empty_config_schema(DOMAIN)
PTZ_STEP_SECONDS = 0.55
DISCOVERY_INTERVAL = 30
STATUS_KEYS = {"155", "170", "172", "173", "185"}
PLATFORMS = (
    Platform.BINARY_SENSOR, Platform.BUTTON, Platform.CAMERA, Platform.NUMBER,
    Platform.SELECT, Platform.SENSOR, Platform.SWITCH,
)
_LOGGER = logging.getLogger(__name__)


async def async_setup(hass, config):
    """Support the legacy opt-in YAML discovery trigger."""
    if DOMAIN in config:
        start_discovery(hass)
    return True


def device_info(device_id, title=MODEL):
    return DeviceInfo(
        identifiers={(DOMAIN, device_id)},
        manufacturer="Furdear",
        model="Europa Pro",
        name=title,
    )


async def async_setup_entry(hass, entry):
    if entry.unique_id == WATCH_ID:
        start_discovery(hass, entry)
        return True
    if is_account(entry):
        account = Account(hass, entry)
        await account.async_load()
        entry.runtime_data = account
        start_discovery(hass, entry)
        return True
    if not entry.data.get("local_key"):
        # Older releases stored only an address. Never import another session.
        raise ConfigEntryAuthFailed(translation_domain=DOMAIN, translation_key="lan_key")
    coordinator = FeederCoordinator(hass, entry, entry.unique_id, entry.data["local_key"])
    initial = get_discovery(hass).initial_reports.pop(entry.unique_id, None)
    if initial and initial[0] == entry.data["host"]:
        coordinator.seed_plan(initial[1], initial[2])
    try:
        await coordinator.async_config_entry_first_refresh()
        entry.runtime_data = coordinator
        await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
        start_discovery(hass, entry)
        if coordinator.cloud_enabled:
            coordinator.start_plan_sync()
    except BaseException:
        await coordinator.async_close()
        raise
    return True


async def async_unload_entry(hass, entry):
    if entry.unique_id == WATCH_ID:
        return True
    if is_account(entry):
        await entry.runtime_data.async_close()
        return True
    if not await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        return False
    await entry.runtime_data.async_close()
    return True


def _plan_store(hass, entry):
    return Store(
        hass, 1, f"{DOMAIN}.meal_plan.{entry.entry_id}", private=True, atomic_writes=True
    )


async def async_remove_entry(hass, entry):
    """Forget the schedule when the user removes the integration."""
    if is_account(entry):
        if not await Account(hass, entry).async_revoke():
            _LOGGER.warning("Could not revoke the deleted Europa Pro session. Check access in the Tuya app")
    elif entry.unique_id != WATCH_ID:
        await _plan_store(hass, entry).async_remove()


def connect_lan(device_id, host, local_key):
    lan = tinytuya.Device(
        device_id, host, local_key,
        version=3.5, connection_timeout=1.5, persist=True,
    )
    lan.set_socketRetryLimit(1)
    lan.set_socketRetryDelay(0.15)
    return lan


def read_status(lan, device_id, on_report=None):
    for _ in range(2):
        packet = lan.status()
        for _ in range(5):
            if isinstance(packet, dict) and str(packet.get("Err")) == "914":
                raise ConfigEntryAuthFailed(translation_domain=DOMAIN, translation_key="lan_key")
            if not isinstance(packet, dict) or "Err" in packet:
                break
            if any(packet.get(key) not in (None, "", device_id) for key in ("devId", "gwId")):
                raise UpdateFailed(translation_domain=DOMAIN, translation_key="lan_response")
            dps = packet.get("dps", {})
            if not isinstance(dps, dict):
                break
            if on_report is not None:
                on_report(dps)
            frames = lan.raw_recv
            if frames and frames[-1].cmd == command_types.DP_QUERY_NEW and STATUS_KEYS <= dps.keys():
                return dps
            # Read past unsolicited reports before sending another query.
            packet = lan.receive()
        lan.close()
    raise UpdateFailed(translation_domain=DOMAIN, translation_key="lan_response")


def verify_address(device_id, host, local_key):
    """After the user's confirmation, verify LAN 3.5 with a status read only."""
    initial = None

    def remember(dps):
        nonlocal initial
        if isinstance(dps.get("223"), str):
            initial = (host, dps["223"], datetime.now(timezone.utc).isoformat())

    lan = connect_lan(device_id, host, local_key)
    try:
        read_status(lan, device_id, remember)
        return initial
    finally:
        lan.close()


class FeederCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Serialize LAN access and keep the most recently observed plan packet."""

    def __init__(self, hass, entry: ConfigEntry, device_id: str, local_key: str):
        super().__init__(
            hass, _LOGGER, config_entry=entry, name=DOMAIN,
            update_interval=timedelta(seconds=2), always_update=False,
        )
        self.device_id = device_id
        self.title = entry.title
        self._lock = asyncio.Lock()
        self._plan = None
        self.plan_from_cache = False
        self._sync_lock = asyncio.Lock()
        self._startup_task = None
        self._closed = False
        self.plan_status = "waiting"
        self.plan_checked_at = None
        self._plan_store = _plan_store(hass, entry)
        self._pending_plan = None
        self._entry = entry
        self._host = entry.data["host"]
        self._local_key = local_key
        self._next_discovery = 0.0
        self._lan = self._connect(self._host)

    def _connect(self, host):
        return connect_lan(self.device_id, host, self._local_key)

    @property
    def cloud_enabled(self):
        opts = self._entry.options
        return bool(opts.get("client_id") and opts.get("client_secret"))

    def start_plan_sync(self):
        self._startup_task = self._entry.async_create_task(
            self.hass, self.async_refresh_plan(), "Read Tuya meal plan"
        )

    async def async_refresh_plan(self, *, manual=False):
        """No network access under the LAN lock. Compare timestamps after GET."""
        if not self.cloud_enabled:
            raise HomeAssistantError(translation_domain=DOMAIN, translation_key="disabled")
        if self._sync_lock.locked():
            if manual:
                raise HomeAssistantError(translation_domain=DOMAIN, translation_key="busy")
            return
        async with self._sync_lock:
            if self._closed:
                return
            self.plan_status = "syncing"
            self.async_update_listeners()
            try:
                opts = self._entry.options
                plan = await async_fetch_plan(
                    async_get_clientsession(self.hass), self.device_id,
                    opts["client_id"], opts["client_secret"],
                )
                async with self._lock:
                    if self._closed:
                        return
                    await self._async_save_reported_plan()
                    if self._plan:
                        old = datetime.fromisoformat(self._plan["received_at"])
                        new = datetime.fromisoformat(plan["received_at"])
                        if new < old:
                            raise PlanError("older_report")
                    await self._plan_store.async_save(plan)
                    self._plan = plan
                    self.plan_from_cache = False
                    self.data = self._snapshot(self.data or {})
                    self.plan_status = "synced"
            except (PlanError, OSError) as err:
                self.plan_status = str(err) if isinstance(err, PlanError) else "storage"
                if manual:
                    raise HomeAssistantError(
                        translation_domain=DOMAIN, translation_key=self.plan_status
                    ) from None
            finally:
                if not self._closed:
                    self.plan_checked_at = datetime.now(timezone.utc)
                    # A cloud response must never mark offline LAN controls available.
                    self.async_update_listeners()

    async def async_close(self):
        self._closed = True
        if self._startup_task and not self._startup_task.done():
            self._startup_task.cancel()
            await asyncio.gather(self._startup_task, return_exceptions=True)
        async with self._lock:
            await self.hass.async_add_executor_job(self._lan.close)

    async def _async_setup(self):
        stored = await self._plan_store.async_load()
        if isinstance(stored, dict) and decode_meal_plan(stored.get("payload")) is not None:
            try:
                stamp = datetime.fromisoformat(stored["received_at"])
            except (KeyError, TypeError, ValueError):
                return
            if stamp.tzinfo is not None:
                self._plan = stored
                self.plan_from_cache = True
                self.plan_status = "cached"

    def _read_status(self):
        try:
            return self._query_status(self._lan)
        except UpdateFailed:
            if monotonic() < self._next_discovery:
                raise
            try:
                devices = scan_addresses([self.device_id])
            except OSError as err:
                raise UpdateFailed(translation_domain=DOMAIN, translation_key="broadcast") from err
            finally:
                self._next_discovery = monotonic() + DISCOVERY_INTERVAL

            host = devices.get(self.device_id)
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
        return read_status(lan, self.device_id, self._remember_plan)

    def seed_plan(self, payload, timestamp):
        self._pending_plan = payload
        self._pending_plan_at = timestamp

    def _remember_plan(self, dps):
        if isinstance(dps.get("223"), str):
            self.seed_plan(dps["223"], datetime.now(timezone.utc).isoformat())

    async def _async_save_reported_plan(self):
        if self._pending_plan is None:
            return
        payload = self._pending_plan
        if decode_meal_plan(payload) is not None:
            plan = {"payload": payload, "received_at": self._pending_plan_at, "source": "lan"}
            await self._plan_store.async_save(plan)
            self._plan = plan
            self.plan_from_cache = False
            self.plan_status = "synced"
        else:
            self.plan_status = "invalid_plan"
        self._pending_plan = None

    def _snapshot(self, dps):
        return {**dps, "meal_plan": self._plan}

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
                    raise HomeAssistantError(translation_domain=DOMAIN, translation_key="manual")
            if dp == "185" or (dp in {"155", "164"} and value is True):
                if status.get("155") is not False:
                    raise HomeAssistantError(translation_domain=DOMAIN, translation_key="lid")
                if str(status.get("170")) != status.get("185"):
                    raise HomeAssistantError(translation_domain=DOMAIN, translation_key="moving")
            if dp == "172" and value == "1" and status.get("155") is not False:
                raise HomeAssistantError(translation_domain=DOMAIN, translation_key="smart")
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
                raise HomeAssistantError(translation_domain=DOMAIN, translation_key="mode")
        await self.async_request_refresh()

    async def _async_write_dp(self, dp, value, *, nowait=False):
        reply = await self.hass.async_add_executor_job(self._lan.set_value, dp, value, nowait)
        if reply and "Err" in reply:
            raise HomeAssistantError(translation_domain=DOMAIN, translation_key="command")
        self._remember_plan((reply or {}).get("dps", {}))

    async def async_step_camera(self, direction):
        """Move briefly, then stop using the same serialized LAN connection."""
        async with self._lock:
            try:
                await self._async_write_dp("119", direction, nowait=True)
                await asyncio.sleep(PTZ_STEP_SECONDS)
            finally:
                await self._async_write_dp("116", True)
