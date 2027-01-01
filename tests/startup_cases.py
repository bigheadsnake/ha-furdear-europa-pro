"""Exercise independent QR accounts and rediscovery across isolated HA boots."""
import asyncio
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from types import SimpleNamespace
from unittest.mock import Mock, patch

from homeassistant import bootstrap, config_entries, core, loader
from homeassistant.helpers import entity_registry
from tinytuya import scanner
from tuya_sharing import CustomerDevice

DOMAIN = "furdear_europa"
KEY = "example-unit-123456"
IP = "192.0.2.42"


async def exercise(hass, phase, scan):
    from custom_components.furdear_europa import config_flow as config
    from custom_components.furdear_europa.camera import FeederCamera
    from ha_smoke import FakeLAN

    flow = hass.config_entries.flow
    entries = hass.config_entries
    assert not entries.async_entries("tuya")
    info = {"uid": "fixture1", "endpoint": "https://example.tuyacn.com",
            "t": 1800000000000, "expire_time": 3600, "terminal_id": "test",
            "access_token": "temporary", "refresh_token": "rotate"}
    if phase == "enable":
        menu = await flow.async_init(DOMAIN, context={"source": "user"})
        fid = menu["flow_id"]
        assert menu["menu_options"] == ["login", "manual"]
        step = await flow.async_configure(fid, {"next_step_id": "login"})
        assert step["step_id"] == "login"
        bad = await flow.async_configure(fid, {"user_code": "bad&data"})
        assert bad["errors"] == {"base": "invalid_code"}
        grant = {"success": True, "result": {"qrcode": "challenge"}}
        with patch.object(config, "login_call", side_effect=[
            grant, (False, {}), grant, (True, info)
        ]) as dialog:
            step = await flow.async_configure(fid, {"user_code": "fixture"})
            assert step["step_id"] == "scan"
            retry = await flow.async_configure(fid, {})
            assert retry["errors"]["base"] == "not_authorized"
            assert (await flow.async_configure(fid, {"renew": True}))["step_id"] == "scan"
            saved = await flow.async_configure(fid, {})
            assert dialog.call_count == 4
            assert saved["type"] == "create_entry", saved
        await hass.async_block_till_done(wait_background_tasks=True)
    account = entries.async_entry_for_domain_unique_id(DOMAIN, "account:fixture1")
    assert account and account.state is config_entries.ConfigEntryState.LOADED
    assert not account.supports_options
    assert not entity_registry.async_entries_for_config_entry(
        entity_registry.async_get(hass), account.entry_id
    )
    assert set(account.runtime_data.manager.device_map) == {KEY}
    active = flow.async_progress_by_handler(DOMAIN)
    assert len(active) == 1, active
    found = active[0]
    assert found["context"]["unique_id"] == KEY
    assert scan.call_args.kwargs["wantids"] == [KEY]
    assert found["step_id"] == "address"
    if phase == "enable":
        flow.async_abort(found["flow_id"])
        token = dict(account.data["token_info"], access_token="updated")
        await hass.async_add_executor_job(account.runtime_data.update_token, token)
        await hass.async_block_till_done()
        assert account.data["token_info"]["access_token"] == "updated"
        print("PASS independent QR, retry and token update without core Tuya")
        return
    assert account.data["token_info"]["access_token"] == "updated"
    flow.async_abort(found["flow_id"])
    account.async_start_reauth(hass)
    await hass.async_block_till_done()
    reauth, = flow.async_progress_by_handler(DOMAIN)
    fid = reauth["flow_id"]
    with patch.object(config, "login_call", side_effect=[
        {"success": True, "result": {"qrcode": "new"}},
        (True, dict(info, uid="someone-else"))
    ]):
        await flow.async_configure(fid, {"user_code": "other"})
        assert (await flow.async_configure(fid, {}))["reason"] == "wrong_account"
    assert account.data["token_info"]["access_token"] == "updated"
    camera = FeederCamera(KEY, account_id=account.entry_id)
    camera.hass = hass
    assert camera.available
    assert await camera.stream_source() == "rtsp://example.invalid/live"
    assert not FeederCamera(KEY).available
    from tuya_sharing.customerapi import ApiRequestException
    from homeassistant.exceptions import HomeAssistantError
    account.runtime_data.manager.get_device_stream_allocate.side_effect = ApiRequestException(
        error_code="1010", error_message="token invalid"
    )
    try:
        await camera.stream_source()
    except HomeAssistantError as exc:
        assert exc.translation_key == "stream"
    else:
        raise AssertionError("Invalid grant accepted")
    await hass.async_block_till_done()
    reauth, = flow.async_progress_by_handler(DOMAIN)
    fid = reauth["flow_id"]
    with patch.object(config, "login_call", side_effect=[
        {"success": True, "result": {"qrcode": "fresh"}},
        (True, dict(info, terminal_id="second"))
    ]):
        await flow.async_configure(fid, {"user_code": "fixture"})
        assert (await flow.async_configure(fid, {}))["reason"] == "reauth_successful"
    await hass.async_block_till_done(wait_background_tasks=True)
    assert account.data["terminal_id"] == "second"
    for item in flow.async_progress_by_handler(DOMAIN):
        assert item["context"]["unique_id"] == KEY
        flow.async_abort(item["flow_id"])
    flow_id = (await flow.async_init(DOMAIN, context={"source": "user"}))["flow_id"]
    await flow.async_configure(flow_id, {"next_step_id": "manual"})
    bad = await flow.async_configure(flow_id, {"device_id": KEY, "local_key": "short"})
    assert bad["errors"]["base"] == "invalid_key"
    with patch("custom_components.furdear_europa.connect_lan", return_value=FakeLAN()):
        added = await flow.async_configure(flow_id, {
            "device_id": KEY, "local_key": "0123456789abcdef", "host": IP,
        })
        assert added["type"] == "create_entry", added
        entry = added["result"]
        await hass.async_block_till_done()
        assert entry.state is config_entries.ConfigEntryState.LOADED
        assert "account_id" not in entry.data
        await entries.async_unload(entry.entry_id)
        entries.async_update_entry(entry, data={"host": IP})
        await entries.async_setup(entry.entry_id)
        await hass.async_block_till_done(wait_background_tasks=True)
        assert entry.state is config_entries.ConfigEntryState.SETUP_ERROR
        reauth, = flow.async_progress_by_handler(DOMAIN)
        assert reauth["step_id"] == "reconfigure", reauth
        step = await flow.async_configure(reauth["flow_id"], {"next_step_id": "refresh_key"})
        assert step["step_id"] == "confirm"
        done = await flow.async_configure(reauth["flow_id"], {})
        assert done["reason"] == "reauth_successful", done
        await hass.async_block_till_done(wait_background_tasks=True)
        assert entry.data["account_id"] == account.entry_id
        assert entry.state is config_entries.ConfigEntryState.LOADED
        await entries.async_unload(account.entry_id)
        assert not camera.available and entry.runtime_data.last_update_success
        with patch("custom_components.furdear_europa.account.Manager") as factory:
            await entries.async_remove(account.entry_id)
            await hass.async_block_till_done(wait_background_tasks=True)
            factory.return_value.unload.assert_called_once_with()
            assert factory.call_args.args[2] == "second"
            assert entry.runtime_data.last_update_success
    print("PASS restart, UID check, own video session, manual LAN, legacy reauth")


def manager(*args):
    from custom_components.furdear_europa.discovery import PRODUCT_ID
    device = CustomerDevice(id=KEY, product_id=PRODUCT_ID, local_key="synthetic",
                            name="Example", online=True)
    other = CustomerDevice(id="other", product_id="different")
    return SimpleNamespace(
        device_map={KEY: device, "other": other}, update_device_cache=Mock(), unload=Mock(),
        customer_api=SimpleNamespace(session=Mock()),
        get_device_stream_allocate=Mock(return_value="rtsp://example.invalid/live"),
    )


async def boot(directory, phase):
    hass = core.HomeAssistant(directory)
    loader.async_setup(hass)
    hass.config.skip_pip = True
    try:
        with (
            patch("custom_components.furdear_europa.account.Manager", side_effect=manager),
            patch("custom_components.furdear_europa.account.LoginControl", side_effect=AssertionError("Real login blocked")),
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
