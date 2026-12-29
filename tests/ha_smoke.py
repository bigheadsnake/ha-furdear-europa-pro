"""Run in a disposable HA environment with TinyTuya installed. No hardware."""

import asyncio
import base64
import importlib
from pathlib import Path
import shutil
import sys
import tempfile
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from homeassistant import bootstrap, core, loader
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry
from tinytuya.core import command_types

DOMAIN = "furdear_europa"
ROOT = Path(__file__).resolve().parents[1]
EXPECTED = {
    "binary_sensor": "lid_open tray_moving",
    "button": "camera_left camera_right",
    "camera": "live",
    "number": "camera_volume",
    "select": "feeding_mode target_tray night_vision motion_sensitivity record_mode",
    "sensor": "current_tray sd_status meal_plan",
    "switch": "cooling heating feeding_lid camera_flip camera_watermark camera_privacy motion_detection sd_recording",
}


class FakeLAN:
    raw_recv = [SimpleNamespace(cmd=command_types.DP_QUERY_NEW)]

    def __init__(self):
        self.dps = {
            "155": False, "164": False, "170": 2, "172": "1", "173": True, "185": "2",
            "105": False, "106": "1", "108": "0", "110": 5, "151": "1", "240": 40,
            "103": False, "104": True, "134": False, "150": False,
        }
        self.writes = []
        self.plan = base64.b64encode(bytes([127, 9, 0, 2, 30, 0, 10, 1, 1])).decode()

    def status(self):
        packet = self.dps.copy()
        if self.plan:
            packet["223"], self.plan = self.plan, None
        return {"dps": packet}

    def set_value(self, dp, value, nowait):
        self.writes.append((dp, value))
        self.dps[dp] = value
        return {}

    def close(self):
        pass


async def exercise(hass):
    feeder = importlib.import_module(f"custom_components.{DOMAIN}")
    device = SimpleNamespace(id="mock-feeder", local_key="synthetic", online=True)
    lan = FakeLAN()
    with (
        patch.object(feeder, "matching_devices", return_value={device.id: (None, device)}),
        patch.object(feeder.FeederCoordinator, "_connect", return_value=lan),
    ):
        flow = hass.config_entries.flow
        step = await flow.async_init(DOMAIN, context={"source": "user"})
        bad = await flow.async_configure(step["flow_id"], {"host": "invalid"})
        assert bad["errors"]["host"] == "invalid_host", bad
        result = await flow.async_configure(step["flow_id"], {"host": "192.0.2.1"})
        assert result["type"] == "create_entry", result
        entry = result["result"]
        await hass.async_block_till_done()
        registry = entity_registry.async_get(hass)
        entities = entity_registry.async_entries_for_config_entry(registry, entry.entry_id)
        expected = {f"{platform}.furdear_europa_pro_{key}" for platform, keys in EXPECTED.items() for key in keys.split()}
        actual = {entity.entity_id for entity in entities}
        assert actual == expected, (expected - actual, actual - expected)
        assert len({entity.device_id for entity in entities} - {None}) == 1
        assert all(entity.device_id for entity in entities)
        assert all(hass.states.get(key) is not None for key in expected)
        print(f"HA registered {len(actual)} entities on one device", sorted(actual), flush=True)
        coordinator = entry.runtime_data
        plan = "sensor.furdear_europa_pro_meal_plan"
        assert hass.states.get(plan).attributes["plans"][0]["heating_enabled"] is False
        assert not lan.writes

        async def blocked(dp, value):
            before = lan.writes.copy()
            try:
                await coordinator.async_set_dp(dp, value)
            except HomeAssistantError:
                assert lan.writes == before
            else:
                raise AssertionError(f"Unexpected command {dp}")

        for dp, value in [("155", True), ("164", True), ("185", "3")]:
            await blocked(dp, value)
        await coordinator.async_set_dp("173", False)
        await coordinator.async_set_dp("172", "0")
        await coordinator.async_set_dp("185", "3")
        await blocked("155", True)
        await blocked("164", True)
        lan.dps["170"] = 3
        await coordinator.async_set_dp("155", True)
        await blocked("172", "1")
        await blocked("185", "1")
        await blocked("164", True)
        await coordinator.async_set_dp("155", False)
        await coordinator.async_set_dp("164", True)
        await coordinator.async_set_dp("164", False)
        await coordinator.async_set_dp("172", "1")
        assert lan.writes == [("173", False), ("172", "0"), ("185", "3"), ("155", True),
                              ("155", False), ("164", True), ("164", False), ("172", "1")]
        # Exercise the button service and ensure a stop command follows the pulse.
        with patch.object(feeder, "PTZ_STEP_SECONDS", 0):
            await hass.services.async_call(
                "button", "press", {"entity_id": "button.furdear_europa_pro_camera_left"},
                blocking=True,
            )
        assert lan.writes[-2:] == [("119", "6"), ("116", True)]

        # An incomplete reply must not replace a working host with a new address.
        candidate = FakeLAN()
        candidate.plan = None
        with (
            patch.object(lan, "status", return_value={"Err": "offline"}),
            patch.object(feeder.scanner, "devices", return_value={device.id: {"ip": "192.0.2.2"}}),
            patch.object(coordinator, "_connect", return_value=candidate),
            patch.object(candidate, "status", return_value={"Err": "mismatch"}),
        ):
            try:
                await coordinator._async_update_data()
            except feeder.UpdateFailed:
                pass
            else:
                raise AssertionError("Accepted an unverified address")
            assert entry.data["host"] == "192.0.2.1"
        coordinator._next_discovery = 0
        with (
            patch.object(lan, "status", return_value={"Err": "offline"}),
            patch.object(feeder.scanner, "devices", return_value={device.id: {"ip": "192.0.2.2"}}),
            patch.object(coordinator, "_connect", return_value=candidate),
        ):
            await coordinator.async_refresh()
            assert entry.data["host"] == "192.0.2.2"
        camera = importlib.import_module(f"custom_components.{DOMAIN}.camera")
        with (
            patch.object(camera.FeederCamera, "_allocate_stream",
                         new=AsyncMock(side_effect=[TimeoutError, "synthetic"])) as allocate,
            patch.object(camera.FeederCamera, "_snapshot", new=AsyncMock(return_value=b"image")),
        ):
            assert await camera.FeederCamera(device.id).async_camera_image() == b"image"
            assert [item.args for item in allocate.await_args_list] == [("hls",), ("rtsp",)]
        # During retry backoff the old worker must exit before HA can attach
        # the next HLS provider. Exercise this even inside the URL reuse window.
        events = []
        video = camera.FeederCamera(device.id)
        settings = SimpleNamespace(preload_stream=True)

        async def finish_worker():
            assert not settings.preload_stream
            events.append("stop")
            asyncio.get_running_loop().call_soon(events.append, "cleanup")

        video.stream = SimpleNamespace(
            available=False, dynamic_stream_settings=settings, stop=finish_worker,
            update_source=lambda source: events.append(source),
        )
        video._hls_source_at = camera.monotonic()
        with patch.object(video, "stream_source", new=AsyncMock(return_value="renewed")) as renew:
            assert await video.async_create_stream() is video.stream
            assert events == ["stop", "cleanup", "renewed"]
            assert settings.preload_stream
            video.stream.available = True
            await video.async_create_stream()
            renew.assert_awaited_once()
            video._hls_source_at -= camera.STREAM_REUSE_SECONDS + 1
            await video.async_create_stream()
            assert events == ["stop", "cleanup", "renewed", "renewed"]
        candidate.plan = "invalid"
        await coordinator.async_refresh()
        assert hass.states.get(plan).state == "收到其他格式"
        assert len(hass.states.get(plan).attributes["plans"]) == 1
        assert await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done()
        assert hass.states.get(plan).attributes["plans"][0]["tray"] == 2
        assert await hass.config_entries.async_unload(entry.entry_id)
        print("PASS config flow, safety checks, writes, PTZ, IP recovery, snapshot fallback, cache, reload and unload")


async def main(path):
    hass = core.HomeAssistant(str(path))
    loader.async_setup(hass)
    hass.config.skip_pip = True
    try:
        assert await bootstrap.async_from_config_dict({"homeassistant": {"time_zone": "UTC"}}, hass)
        await exercise(hass)
    finally:
        await hass.async_stop(force=True)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as directory:
        base = Path(directory)
        shutil.copytree(ROOT / "custom_components" / DOMAIN, base / "custom_components" / DOMAIN)
        sys.path.insert(0, directory)
        asyncio.run(main(base))
