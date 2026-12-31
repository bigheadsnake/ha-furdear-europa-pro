"""Exercise the official Tuya integration across two isolated HA boots."""

import asyncio
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from types import SimpleNamespace
from unittest.mock import Mock, patch

from homeassistant import bootstrap, config_entries, core, loader
from homeassistant.components import tuya
from homeassistant.helpers import device_registry, entity_registry
from tinytuya import scanner
from tuya_sharing import CustomerDevice

DOMAIN = "furdear_europa"
KEY = "example-unit-123456"
IP = "192.0.2.42"


async def exercise(hass, phase, scan):
    from custom_components.furdear_europa.discovery import PRODUCT_ID, WATCH_ID

    flow = hass.config_entries.flow
    entries = hass.config_entries
    if phase == "enable":
        step = await flow.async_init(DOMAIN, context={"source": "user"})
        assert step["step_id"] == "watch" and not step["data_schema"].schema
        saved = await flow.async_configure(step["flow_id"], {})
        assert saved["type"] == "create_entry"
        await hass.async_block_till_done(wait_background_tasks=True)
        duplicate = await flow.async_init(DOMAIN, context={"source": "user"})
        assert duplicate["reason"] == "watch_exists", duplicate
    watch = entries.async_entry_for_domain_unique_id(DOMAIN, WATCH_ID)
    assert watch and watch.state is config_entries.ConfigEntryState.LOADED
    assert not watch.data and not watch.supports_options and not scan.called
    assert not entity_registry.async_entries_for_config_entry(
        entity_registry.async_get(hass), watch.entry_id
    )
    if phase == "enable":
        print("PASS discovery enabled with no YAML, credentials, hardware or entities")
        return

    def device(key, product):
        return CustomerDevice(
            id=key, product_id=product, local_key="synthetic", name="Example", online=True,
            category="test_feeder", product_name="Example Feeder", sub=False, uuid=key, ip=IP,
        )

    def offline(listener):
        listener.manager = SimpleNamespace(
            device_map={KEY: device(KEY, PRODUCT_ID), "other": device("other", "other")},
            mq=None, refresh_mq=Mock(), remove_device_listener=Mock(),
        )

    account = config_entries.ConfigEntry(
        domain="tuya", title="Offline", data={}, options={}, version=1, minor_version=1,
        source="user", unique_id="synthetic", discovery_keys={}, subentries_data=(),
    )
    with patch.object(tuya.DeviceListener, "initialize", offline):
        await entries.async_add(account)
        await hass.async_block_till_done(wait_background_tasks=True)
        assert account.state is config_entries.ConfigEntryState.LOADED
        assert any(("tuya", KEY) in item.identifiers for item in
                   device_registry.async_entries_for_config_entry(
                       device_registry.async_get(hass), account.entry_id))
        found = flow.async_progress_by_handler(DOMAIN)
        assert len(found) == 1 and found[0]["context"]["unique_id"] == KEY, found
        assert scan.call_count == 1 and scan.call_args.kwargs["wantids"] == [KEY]
        assert found[0]["step_id"] == "address", found
        scan.return_value = {KEY: {"ip": IP, "gwId": KEY}}
        retry = await flow.async_configure(found[0]["flow_id"], {})
        assert retry["step_id"] == "confirm" and retry["description_placeholders"]["host"] == IP
        flow.async_abort(retry["flow_id"])
        assert await entries.async_reload(watch.entry_id)
        await hass.async_block_till_done(wait_background_tasks=True)
        found = flow.async_progress_by_handler(DOMAIN)
        assert len(found) == 1 and found[0]["step_id"] == "confirm", found
        flow.async_abort(found[0]["flow_id"])
        await entries.async_remove(watch.entry_id)
        assert await entries.async_reload(account.entry_id)
        await hass.async_block_till_done(wait_background_tasks=True)
        assert not flow.async_progress_by_handler(DOMAIN)
    print("PASS persisted discovery, official Tuya setup, missing UDP, retry, reload and removal")


async def boot(directory, phase):
    hass = core.HomeAssistant(directory)
    loader.async_setup(hass)
    hass.config.skip_pip = True
    try:
        with (
            patch.object(scanner, "devices", return_value={}) as scan,
            patch("tinytuya.Device", side_effect=AssertionError("Real device blocked")) as lan,
        ):
            config = {
                "homeassistant": {"time_zone": "UTC"},
                "http": {"server_host": "127.0.0.1", "server_port": 18129},
            }
            assert await bootstrap.async_from_config_dict(config, hass)
            await hass.async_start()
            await hass.async_block_till_done(wait_background_tasks=True)
            await exercise(hass, phase, scan)
            assert not lan.called
    finally:
        await hass.async_stop(force=True)


if __name__ == "__main__":
    if len(sys.argv) == 1:
        with tempfile.TemporaryDirectory() as directory:
            shutil.copytree(Path(__file__).resolve().parents[1] / "custom_components" / DOMAIN,
                            Path(directory) / "custom_components" / DOMAIN)
            for phase in ("enable", "restart"):
                subprocess.run([sys.executable, "-B", __file__, directory, phase], check=True)
    else:
        sys.path.insert(0, sys.argv[1])
        asyncio.run(boot(*sys.argv[1:]))
