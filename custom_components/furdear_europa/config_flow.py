"""Set up the feeder already paired with the official Tuya integration."""

import ipaddress

import voluptuous as vol
from homeassistant import config_entries

from . import DOMAIN, matching_devices


class FurdearConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Bind a LAN address to a matching Tuya device."""

    async def async_step_user(self, user_input=None):
        errors = {}
        if user_input is not None:
            try:
                host = str(ipaddress.IPv4Address(user_input["host"]))
            except ipaddress.AddressValueError:
                errors["host"] = "invalid_host"
            else:
                devices = matching_devices(self.hass)
                if len(devices) == 1:
                    device_id = next(iter(devices))
                    await self.async_set_unique_id(device_id)
                    self._abort_if_unique_id_configured()
                    return self.async_create_entry(
                        title="Furdear Europa Pro", data={"host": host}
                    )
                errors["base"] = "device_count"
        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema({vol.Required("host"): str}),
            errors=errors,
        )
