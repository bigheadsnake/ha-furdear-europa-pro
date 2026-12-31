"""Match paired Tuya feeders with LAN announcements without polling other devices."""

import asyncio
from collections import Counter
from ipaddress import IPv4Address
from threading import Lock
from time import monotonic

from homeassistant import config_entries
from homeassistant.core import callback
from homeassistant.helpers import device_registry as dr, discovery_flow
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.start import async_at_start
from tinytuya import scanner

DOMAIN = "furdear_europa"
PRODUCT_ID = "wyrbgb458365ktpa"
MODEL = "Furdear Europa Pro"
DISCOVERY_SECONDS = 8
CACHE_SECONDS = 15
_SCAN_LOCK = Lock()
_KEY = f"{DOMAIN}.discovery"
WATCH_ID = "furdear:discovery"  # Reserved, never a physical Tuya device ID.


def matching_devices(hass):
    """The account device ID, never the name or IP, identifies a feeder."""
    result = {}
    for entry in hass.config_entries.async_loaded_entries("tuya"):
        manager = getattr(entry.runtime_data, "manager", None)
        if not manager:
            continue
        for device in manager.device_map.values():
            if device.product_id != PRODUCT_ID or not device.id:
                continue
            # A shared device can also appear in a second account without a key.
            if device.id not in result or not result[device.id][1].local_key:
                result[device.id] = (manager, device)
    return result


def display_name(device, devices):
    """Keep the original title for a single feeder and distinguish identical names."""
    if len(devices) == 1:
        return MODEL
    name = (getattr(device, "name", None) or MODEL).strip() or MODEL
    suffix = device.id[-6:]
    if sum(key.endswith(suffix) for key in devices) > 1:
        # Keep the short label even for units with matching ID suffixes.
        number = sorted(key for key in devices if key.endswith(suffix)).index(device.id) + 1
        suffix = f"{suffix}-{number}"
    return f"{name} ({suffix})"


def valid_host(value):
    address = IPv4Address(value)
    if (address.is_unspecified or address.is_loopback or address.is_multicast
            or address.is_reserved or not address.is_private):
        raise ValueError("Expected a local unicast address")
    return str(address)


def scan_addresses(ids):
    """One UDP discovery window. Never force-scan subnets or open control sockets."""
    if not ids:
        return {}
    # Discovery and coordinator IP recovery use the same UDP ports.
    with _SCAN_LOCK:
        reports = scanner.devices(
            scantime=DISCOVERY_SECONDS, color=False, poll=False, forcescan=False,
            byID=True, show_timer=False, wantids=list(ids),
            # A nonempty ID-only list prevents TinyTuya loading devices.json.
            tuyadevices=[{"id": key} for key in ids],
        )
    if not isinstance(reports, dict):
        return {}
    addresses = {}
    for key in ids:
        item = reports.get(key)
        if not isinstance(item, dict) or item.get("gwId", key) != key:
            continue
        try:
            addresses[key] = valid_host(item.get("ip"))
        except ValueError:
            continue
    counts = Counter(addresses.values())
    return {key: ip for key, ip in addresses.items() if counts[ip] == 1}


def _unconfigured(hass):
    return {
        key for key, (_, device) in matching_devices(hass).items()
        if device.local_key and not hass.config_entries.async_entry_for_domain_unique_id(
            DOMAIN, key
        )
    }


class FeederDiscovery:
    """Coalesce parallel HA discovery events and restrict results to paired devices."""

    def __init__(self, hass):
        self.hass = hass
        self._lock = asyncio.Lock()
        self._until = 0.0
        self._ids = set()
        self._addresses = {}
        # Pairing can consume a one-off DP 223 before the coordinator connects.
        self.initial_reports = {}
        self._subscriptions = []
        self._owners = set()
        self._generation = 0

    async def addresses(self, ids, *, retry=False):
        if not ids:
            return {}
        async with self._lock:
            if retry or not ids <= self._ids or monotonic() >= self._until:
                try:
                    self._addresses = await self.hass.async_add_executor_job(
                        scan_addresses, sorted(ids)
                    )
                except OSError:
                    self._addresses = {}
                self._ids = set(ids)
                self._until = monotonic() + CACHE_SECONDS
            return {key: ip for key, ip in self._addresses.items() if key in ids}

    async def async_suggest(self, hass):
        """Only offer devices paired with Tuya. Address discovery can be retried."""
        generation = self._generation
        if not self._subscriptions:
            return
        pending = {
            item["context"].get("unique_id")
            for item in hass.config_entries.flow.async_progress_by_handler(DOMAIN)
        }
        candidates = _unconfigured(hass) - pending
        if not candidates:
            return
        addresses = await self.addresses(candidates)
        if generation != self._generation:
            return
        # The account or the user's decision may have changed during the UDP window.
        for key in sorted(candidates & _unconfigured(hass)):
            discovery_flow.async_create_flow(
                hass, DOMAIN, {"source": config_entries.SOURCE_INTEGRATION_DISCOVERY},
                {"device_id": key, "host": addresses.get(key)},
            )

    @callback
    def _entry_changed(self, change, entry):
        if entry.domain == "tuya" and entry.state is config_entries.ConfigEntryState.LOADED:
            self._schedule()

    @callback
    def _device_added(self, event):
        if event.data["action"] != "create":
            return
        device = dr.async_get(self.hass).async_get(event.data["device_id"])
        if device and any(domain == "tuya" for domain, _ in device.identifiers):
            self._schedule()

    @callback
    def _schedule(self):
        self.hass.async_create_background_task(
            self.async_suggest(self.hass), "Discover paired Europa Pro feeders"
        )

    @callback
    def listen(self, owner=None):
        if owner is not None:
            self._owners.add(owner)
        if self._subscriptions:
            return
        self._subscriptions = [
            async_dispatcher_connect(
                self.hass, config_entries.SIGNAL_CONFIG_ENTRY_CHANGED, self._entry_changed
            ),
            self.hass.bus.async_listen(dr.EVENT_DEVICE_REGISTRY_UPDATED, self._device_added),
        ]

    @callback
    def release(self, owner):
        self._owners.discard(owner)
        if self._owners:
            return
        self._generation += 1
        for unsubscribe in self._subscriptions:
            unsubscribe()
        self._subscriptions.clear()
        self._until = 0.0


@callback
def get_discovery(hass):
    if _KEY not in hass.data:
        hass.data[_KEY] = FeederDiscovery(hass)
    return hass.data[_KEY]


@callback
def start_discovery(hass, entry=None):
    finder = get_discovery(hass)
    owner = entry.entry_id if entry else "yaml"
    finder.listen(owner)
    if entry:
        entry.async_on_unload(lambda: finder.release(owner))
    async_at_start(hass, finder.async_suggest)
