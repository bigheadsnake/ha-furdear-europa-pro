"""Pair through a separate QR grant or explicit LAN credentials."""

import re

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.core import callback
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers import selector
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import TextSelector, TextSelectorConfig, TextSelectorType
from homeassistant.helpers.update_coordinator import UpdateFailed

from . import verify_address
from .account import CLIENT_ID, SCHEMA, SDK_ERRORS, credentials, login_call
from .cloud import PlanError, async_fetch_plan
from .discovery import DOMAIN, WATCH_ID, display_name, get_discovery, is_account, matching_devices, valid_host


class FurdearConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Bind a LAN address to a matching Tuya device."""

    @classmethod
    @callback
    def async_supports_options_flow(cls, config_entry):
        return config_entry.unique_id != WATCH_ID and not is_account(config_entry)

    @staticmethod
    @callback
    def async_get_options_flow(config_entry):
        return PlanOptions()

    _device = None
    _manual_key = None
    _challenge = None
    _code = None
    _account = None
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
        finder.listen()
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
        choices = ["login", "manual"]
        if self._eligible():
            choices.insert(0, "paired")
        return self.async_show_menu(step_id="user", menu_options=choices)

    async def async_step_login(self, user_input=None):
        errors = {}
        if user_input is not None:
            code = user_input["user_code"].strip()
            if not re.fullmatch(r"[a-zA-Z0-9_-]{4,64}", code):
                errors["base"] = "invalid_code"
            else:
                try:
                    response = await self.hass.async_add_executor_job(
                        login_call, "qr_code", CLIENT_ID, SCHEMA, code
                    )
                    if response.get("success") and response["result"]["qrcode"]:
                        self._challenge = response["result"]["qrcode"]
                        self._code = code
                        return await self.async_step_scan()
                    errors["base"] = "invalid_code"
                except SDK_ERRORS:
                    errors["base"] = "cloud_unavailable"
        return self.async_show_form(
            step_id="login", data_schema=vol.Schema({vol.Required("user_code"): str}),
            errors=errors,
        )

    async def async_step_scan(self, user_input=None):
        if not self._challenge:
            return await self.async_step_login()
        errors = {}
        if user_input is not None:
            if user_input.get("renew"):
                return await self.async_step_login({"user_code": self._code})
            try:
                ok, info = await self.hass.async_add_executor_job(
                    login_call, "login_result", self._challenge, CLIENT_ID, self._code
                )
                if ok:
                    data = credentials(self._code, info)
                    self._challenge = None
                    unique = "account:" + data["token_info"]["uid"]
                    await self.async_set_unique_id(unique)
                    if self.source in ("reauth", "reconfigure"):
                        entry = self._existing()
                        if entry.unique_id != unique:
                            return self.async_abort(reason="wrong_account")
                        return self.async_update_reload_and_abort(entry, data=data)
                    self._abort_if_unique_id_configured()
                    return self.async_create_entry(title="Europa Pro · Tuya", data=data)
                errors["base"] = "not_authorized"
            except SDK_ERRORS:
                errors["base"] = "cloud_unavailable"
        return self.async_show_form(
            step_id="scan",
            data_schema=vol.Schema({
                vol.Optional("QR"): selector.QrCodeSelector(
                    selector.QrCodeSelectorConfig(
                        data=f"tuyaSmart--qrLogin?token={self._challenge}", scale=5,
                        error_correction_level=selector.QrErrorCorrectionLevel.QUARTILE,
                    )
                ),
                vol.Optional("renew", default=False): bool,
            }), errors=errors,
        )

    def _existing(self):
        if self.source == "reauth":
            return self._get_reauth_entry()
        if self.source == "reconfigure":
            return self._get_reconfigure_entry()
        return None

    async def async_step_reauth(self, entry_data):
        return await self.async_step_reconfigure()

    async def async_step_reconfigure(self, user_input=None):
        entry = self._existing()
        if is_account(entry):
            return await self.async_step_login()
        if entry.unique_id == WATCH_ID:
            return self.async_abort(reason="legacy_watch")
        self._device = entry.unique_id
        self._title = entry.title
        self._host = entry.data.get("host")
        options = ["manual"]
        if (pair := matching_devices(self.hass).get(self._device)) and pair[1].local_key:
            options.insert(0, "refresh_key")
        return self.async_show_menu(step_id="reconfigure", menu_options=options)

    async def async_step_refresh_key(self, user_input=None):
        return await self._select(self._device, self._host)

    async def async_step_manual(self, user_input=None):
        errors = {}
        entry = self._existing()
        if user_input is not None:
            key = entry.unique_id if entry else user_input["device_id"].strip()
            secret = user_input["local_key"]
            if not re.fullmatch(r"[a-zA-Z0-9_-]{6,64}", key) or len(secret.encode()) != 16:
                errors["base"] = "invalid_key"
            else:
                self._manual_key = secret
                self._device = key
                if not entry:
                    await self.async_set_unique_id(key)
                    self._abort_if_unique_id_configured()
                self._title = entry.title if entry else f"Europa Pro ({key[-6:]})"
                self.context["title_placeholders"] = {"name": self._title}
                address = user_input.get("host", "").strip()
                if address:
                    return await self._finish(address)
                self._host = (await get_discovery(self.hass).addresses({key})).get(key)
                if self._host:
                    return await self.async_step_confirm()
                return await self.async_step_address()
        schema = {} if entry else {vol.Required("device_id"): str}
        schema[vol.Required("local_key")] = TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))
        schema[vol.Optional("host", default=self._host or "")] = str
        return self.async_show_form(step_id="manual", data_schema=vol.Schema(schema), errors=errors)

    async def async_step_paired(self, user_input=None):
        devices = matching_devices(self.hass)
        eligible = self._eligible()
        if not eligible:
            if set(devices) <= self._async_current_ids():
                return self.async_abort(reason="already_configured")
            return self.async_abort(reason="no_local_key")
        if user_input is None and len(eligible) > 1:
            choices = {k: display_name(v, devices) for k, v in eligible.items()}
            return self.async_show_form(
                step_id="paired",
                data_schema=vol.Schema({vol.Required("device_id"): vol.In(choices)}),
            )
        key = user_input["device_id"] if user_input else next(iter(eligible))
        if key not in eligible:
            return self.async_abort(reason="not_paired")
        return await self._select(key)

    async def _select(self, key, host=None):
        self._device = key
        if not self._existing():
            await self.async_set_unique_id(key)
            self._abort_if_unique_id_configured()
        devices = matching_devices(self.hass)
        if key not in devices or not devices[key][1].local_key:
            return self.async_abort(reason="not_paired")
        self._account = devices[key][0].entry.entry_id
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
        addresses = await finder.addresses({self._device}, retry=True)
        self._host = addresses.get(self._device)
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
        existing = self._existing()
        if not existing:
            self._abort_if_unique_id_configured()
        try:
            host = valid_host(value)
        except ValueError:
            return self._address_form("invalid_host")
        if any(entry is not existing and entry.data.get("host") == host for entry in self._async_current_entries()):
            return self._address_form("host_in_use")
        data = {"host": host}
        if self._manual_key:
            data["local_key"] = self._manual_key
        else:
            pair = matching_devices(self.hass, self._account).get(self._device)
            if not pair or not pair[1].local_key:
                return self.async_abort(reason="not_paired")
            data.update(local_key=pair[1].local_key, account_id=self._account)
        try:
            initial = await self.hass.async_add_executor_job(
                verify_address, self._device, host, data["local_key"]
            )
        except ConfigEntryAuthFailed:
            return self.async_abort(reason="key_rejected")
        except (OSError, ValueError, UpdateFailed):
            return self._address_form("cannot_connect")
        if not existing:
            self._abort_if_unique_id_configured()
        if initial:
            get_discovery(self.hass).initial_reports[self._device] = initial
        if existing:
            return self.async_update_reload_and_abort(existing, data=data)
        return self.async_create_entry(title=self._title, data=data)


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
