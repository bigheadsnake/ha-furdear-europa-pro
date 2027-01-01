"""Independent, opt-in Tuya Device Sharing sessions for discovery and video."""

import asyncio
from functools import partial
import re
from urllib.parse import urlsplit

from homeassistant.core import callback
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryNotReady, HomeAssistantError
from requests import RequestException
from tuya_sharing import LoginControl, Manager, SharingTokenListener
from tuya_sharing.customerapi import ApiRequestException
from tuya_sharing.exceptions import TuyaSDKException

from .discovery import DOMAIN, PRODUCT_ID

# Public protocol identifiers for Tuya's Home Assistant QR endpoint.
# No HA Tuya config entry, client instance, user token or device cache is used.
CLIENT_ID = "HA_3y9q4ak7g4ephrvke"
SCHEMA = "haauthorize"
AUTH_CODES = {"1010", "1011", "1012", "1013", "1014"}
TOKEN_FIELDS = ("t", "uid", "expire_time", "access_token", "refresh_token")
SDK_ERRORS = (RequestException, TuyaSDKException, KeyError, TypeError, ValueError, AttributeError, OSError)


def login_call(method, *args):
    """The one-time QR challenge, not an HTTP cookie, links the two requests."""
    client = LoginControl()
    try:
        return getattr(client, method)(*args)
    finally:
        client.session.close()


def credentials(user_code, info):
    endpoint = info["endpoint"].rstrip("/")
    parts = urlsplit(endpoint)
    if (parts.scheme != "https" or not parts.hostname or parts.netloc != parts.hostname
            or not parts.hostname.endswith((".tuya.com", ".tuyacn.com", ".tuyaeu.com",
                                            ".tuyaus.com", ".tuyain.com"))
            or parts.path or parts.query or parts.fragment):
        raise ValueError("Unexpected Tuya endpoint")
    token = {key: info[key] for key in TOKEN_FIELDS}
    if not all(token.values()) or not info["terminal_id"]:
        raise ValueError("Missing grant")
    return {"user_code": user_code, "endpoint": endpoint,
            "terminal_id": info["terminal_id"], "token_info": token}


def auth_error(exc):
    return (isinstance(exc, ApiRequestException)
            and (str(exc.error_code) in AUTH_CODES or
                 re.search(r"token.*(invalid|expir)|sign invalid|unauthorized",
                           str(exc.error_message), re.I)))


class Account(SharingTokenListener):
    """One account entry owns one HTTP session. Never start MQTT or send commands."""

    def __init__(self, hass, entry):
        self.hass = hass
        self.entry = entry
        self._lock = asyncio.Lock()
        self._closed = False
        self._terminal = entry.data["terminal_id"]
        data = entry.data
        self.manager = Manager(CLIENT_ID, data["user_code"], data["terminal_id"],
                               data["endpoint"], dict(data["token_info"]), self)

    def update_token(self, token_info):
        self.hass.loop.call_soon_threadsafe(self._save, dict(token_info))

    @callback
    def _save(self, token):
        if (not self._closed and self.entry.data["terminal_id"] == self._terminal
                and token.get("uid") == self.entry.data["token_info"]["uid"]
                and self.hass.config_entries.async_get_entry(self.entry.entry_id) is self.entry):
            self.hass.config_entries.async_update_entry(
                self.entry, data={**self.entry.data, "token_info": token}
            )

    def _load(self):
        self.manager.update_device_cache()
        # Drop unrelated home devices and their local keys from our working set.
        self.manager.device_map = {
            d.id: d for d in self.manager.device_map.values()
            if d.product_id == PRODUCT_ID and d.id
        }

    async def _run(self, method, *args):
        async with self._lock:
            if self._closed:
                raise OSError("Session closed")
            # Keep session operations serialized even if an image request times out.
            job = self.hass.async_add_executor_job(partial(method, *args))
            try:
                return await asyncio.shield(job)
            except asyncio.CancelledError:
                await asyncio.gather(job, return_exceptions=True)
                raise

    async def async_load(self):
        try:
            await self._run(self._load)
        except SDK_ERRORS as exc:
            await self.async_close()
            if auth_error(exc):
                raise ConfigEntryAuthFailed from None
            raise ConfigEntryNotReady(translation_domain=DOMAIN, translation_key="tuya_setup") from None

    async def async_stream(self, device_id, protocol):
        if device_id not in self.manager.device_map:
            raise HomeAssistantError(translation_domain=DOMAIN, translation_key="tuya")
        try:
            return await self._run(self.manager.get_device_stream_allocate, device_id, protocol)
        except SDK_ERRORS as exc:
            if auth_error(exc):
                self.entry.async_start_reauth(self.hass)
            raise HomeAssistantError(translation_domain=DOMAIN, translation_key="stream") from None

    async def async_revoke(self):
        """Expiring this terminal must only happen when its account is deleted."""
        try:
            await self._run(self.manager.unload)
        except SDK_ERRORS:
            return False
        finally:
            await self.async_close()
        return True

    async def async_close(self):
        async with self._lock:
            self._closed = True
            await self.hass.async_add_executor_job(self.manager.customer_api.session.close)
