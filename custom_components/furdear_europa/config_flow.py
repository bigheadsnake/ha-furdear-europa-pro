"""Set up the feeder already paired with the official Tuya integration."""

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import TextSelector, TextSelectorConfig, TextSelectorType
from homeassistant.helpers.update_coordinator import UpdateFailed

from . import verify_address
from .cloud import PlanError, async_fetch_plan
from .discovery import DOMAIN, WATCH_ID, display_name, get_discovery, matching_devices, valid_host


class FurdearConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Bind a LAN address to a matching Tuya device."""

    @classmethod
    @callback
    def async_supports_options_flow(cls, config_entry):
        return config_entry.unique_id != WATCH_ID

    @staticmethod
    @callback
    def async_get_options_flow(config_entry):
        return PlanOptions()

    _host = None
    _title = ""

    def _eligible(self):
        configured = self._async_current_ids()
        return {
            key: pair[1] for key, pair in matching_devices(self.hass).items()
            if key not in configured and pair[1].local_key
        }

    async def async_step_dhcp(self, discovery_info):
        """A DHCP match is a hint only. Require a matching paired UDP identity."""
        finder = get_discovery(self.hass)
        finder.listen()  # Also handle a Tuya login after this DHCP event.
        eligible = self._eligible()
        addresses = await finder.addresses(set(eligible))
        matches = [key for key, ip in addresses.items() if ip == discovery_info.ip]
        if len(matches) != 1:
            return self.async_abort(reason="not_paired")
        return await self._select(matches[0], discovery_info.ip)

    async def async_step_integration_discovery(self, discovery_info):
        """An initialized integration found another paired feeder."""
        return await self._select(discovery_info["device_id"], discovery_info["host"])

    async def async_step_user(self, user_input=None):
        """Select an account device first. LAN discovery is optional."""
        devices = matching_devices(self.hass)
        if not devices and user_input is None:
            return await self.async_step_watch()
        eligible = self._eligible()
        if not eligible:
            if set(devices) <= self._async_current_ids():
                return self.async_abort(reason="already_configured")
            return self.async_abort(reason="no_local_key")
        if user_input is None and len(eligible) > 1:
            choices = {k: display_name(v, devices) for k, v in eligible.items()}
            return self.async_show_form(
                step_id="user",
                data_schema=vol.Schema({vol.Required("device_id"): vol.In(choices)}),
            )
        key = user_input["device_id"] if user_input else next(iter(eligible))
        if key not in eligible:
            return self.async_abort(reason="not_paired")
        return await self._select(key)

    async def async_step_watch(self, user_input=None):
        """Allow discovery across restarts before Tuya has any paired feeders."""
        await self.async_set_unique_id(WATCH_ID)
        if WATCH_ID in self._async_current_ids():
            return self.async_abort(reason="watch_exists")
        if user_input is None:
            return self.async_show_form(step_id="watch", data_schema=vol.Schema({}), last_step=True)
        return self.async_create_entry(title="Furdear Europa Pro · Auto Discovery", data={})

    async def _select(self, key, host=None):
        await self.async_set_unique_id(key)
        self._abort_if_unique_id_configured()
        devices = matching_devices(self.hass)
        if key not in devices or not devices[key][1].local_key:
            return self.async_abort(reason="not_paired")
        self._title = display_name(devices[key][1], devices)
        self.context["title_placeholders"] = {"name": self._title}
        if host is None and self.source != config_entries.SOURCE_INTEGRATION_DISCOVERY:
            addresses = await get_discovery(self.hass).addresses(set(self._eligible()))
            host = addresses.get(key)
        if not host:
            return await self.async_step_address()
        self._host = host
        return await self.async_step_confirm()

    async def async_step_confirm(self, user_input=None):
        if user_input is not None:
            return await self._finish(self._host)
        return self.async_show_form(
            step_id="confirm", data_schema=vol.Schema({}),
            description_placeholders={"name": self._title, "host": self._host},
            last_step=True,
        )

    async def async_step_address(self, user_input=None):
        """Retry the UDP scan on a blank submission, or accept a manual override."""
        if user_input is None:
            return self._address_form()
        host = user_input.get("host", "").strip()
        if host:
            return await self._finish(host)
        finder = get_discovery(self.hass)
        addresses = await finder.addresses({self.unique_id}, retry=True)
        self._host = addresses.get(self.unique_id)
        if not self._host:
            return self._address_form("not_found")
        return await self.async_step_confirm()

    def _address_form(self, error=None):
        return self.async_show_form(
            step_id="address",
            data_schema=vol.Schema({vol.Optional("host"): str}),
            description_placeholders={"name": self._title},
            errors={"base": error} if error else {},
        )

    async def _finish(self, value):
        self._abort_if_unique_id_configured()
        try:
            host = valid_host(value)
        except ValueError:
            return self._address_form("invalid_host")
        if any(entry.data.get("host") == host for entry in self._async_current_entries()):
            return self._address_form("host_in_use")
        pair = matching_devices(self.hass).get(self.unique_id)
        if not pair or not pair[1].local_key:
            return self.async_abort(reason="not_paired")
        try:
            initial = await self.hass.async_add_executor_job(
                verify_address, self.unique_id, host, pair[1].local_key
            )
        except (OSError, ValueError, UpdateFailed):
            return self._address_form("cannot_connect")
        self._abort_if_unique_id_configured()
        if initial:
            get_discovery(self.hass).initial_reports[self.unique_id] = initial
        return self.async_create_entry(title=self._title, data={"host": host})


class PlanOptions(config_entries.OptionsFlowWithReload):
    """Store only explicitly enabled developer credentials in HA options."""

    async def async_step_init(self, user_input=None):
        current = self.config_entry.options
        errors = {}
        if user_input is not None:
            if not user_input["cloud_enabled"]:
                return self.async_create_entry(title="", data={})
            client = user_input.get("client_id", "").strip()
            secret = user_input.get("client_secret", "").strip()
            if not client and not secret and current:
                return self.async_create_entry(title="", data=dict(current))
            if not secret or not client.isascii() or not client.isalnum():
                errors["base"] = "credentials"
            else:
                try:
                    await async_fetch_plan(
                        async_get_clientsession(self.hass), self.config_entry.unique_id,
                        client, secret,
                    )
                except PlanError as err:
                    errors["base"] = str(err)
                if not errors or errors["base"] == "no_plan":
                    return self.async_create_entry(
                        title="", data={"client_id": client, "client_secret": secret},
                    )
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema({
                vol.Required("cloud_enabled", default=bool(current)): bool,
                vol.Optional("client_id"): str,
                vol.Optional("client_secret"): TextSelector(
                    TextSelectorConfig(type=TextSelectorType.PASSWORD)
                ),
            }),
            errors=errors,
        )
