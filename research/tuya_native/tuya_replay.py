"""Run four independent HA Core Tuya discovery cases with synthetic accounts."""

import ast
import asyncio
from contextlib import nullcontext
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from unittest.mock import Mock, patch

from homeassistant import bootstrap, config_entries, core, loader
from homeassistant.components import tuya
from homeassistant.helpers import entity_registry as er
from tuya_device_handlers.devices import register_tuya_quirks
from tuya_device_handlers.device_wrapper.service_feeder_schedule import (
    get_feeder_schedule_wrapper,
)
from tuya_sharing import CustomerDevice, Manager

from platforms import CATEGORY, proposed_platforms

QUIRK = Path(__file__).with_name("quirk.py")
CASES = ("stock", "quirk", "descriptions", "both")
# Independent expected codes. Check the SDK mapping as well as entity states.
CODES = {
    155: "manu_feed", 164: "manu_hot", 170: "palte_num", 172: "feed_mode",
    173: "manu_cool", 174: "feed_status", 184: "cur_palte_num",
    185: "ctrl_rotate_plate_num",
}


def model_id():
    """Read the matching constant without registering the quirk in control runs."""
    for node in ast.parse(QUIRK.read_text(encoding="utf-8")).body:
        if isinstance(node, ast.Assign) and node.targets[0].id == "PRODUCT_ID":
            return ast.literal_eval(node.value)
    raise ValueError("Missing model constant")


def sample(key, model):
    return CustomerDevice(
        id=key, name=key, product_id=model, product_name="Simulated feeder",
        category=CATEGORY, online=True, support_local=True, uuid=key, sub=False,
        status={}, status_range={}, function={}, local_strategy={},
    )


async def run(path, case):
    has_mapping = case in ("quirk", "both")
    has_platforms = case in ("descriptions", "both")
    product = model_id()
    hass = core.HomeAssistant(str(path))
    loader.async_setup(hass)
    hass.config.skip_pip = True
    quirks = path / "tuya_quirks"
    quirks.mkdir()
    if has_mapping:
        shutil.copyfile(QUIRK, quirks / f"{CATEGORY}_{product.lower()}.py")

    target = sample("demo1", product)
    other = sample("demo2", "other-model")
    other.status["manu_cool"] = True  # Deliberate code collision.
    manager = Manager.__new__(Manager)
    manager.device_map = {target.id: target, other.id: other}
    manager.mq = None
    manager.device_listeners = set()
    manager.refresh_mq = Mock()
    manager.send_commands = Mock(side_effect=AssertionError("Unexpected write"))

    def initialize(listener):
        register_tuya_quirks(str(quirks))
        listener.manager = manager
        manager.device_listeners.add(listener)

    try:
        config = {
            "homeassistant": {"time_zone": "UTC"},
            "http": {"server_host": "127.0.0.1", "server_port": 18129},
        }
        assert await bootstrap.async_from_config_dict(config, hass)
        await hass.async_start()
        with (
            patch.object(tuya.DeviceListener, "initialize", initialize),
            proposed_platforms(product) if has_platforms else nullcontext(),
        ):
            entry = config_entries.ConfigEntry(
                domain="tuya", title="Test", data={}, options={}, version=1,
                minor_version=1, source="user", unique_id="sim",
                discovery_keys={}, subentries_data=(),
            )
            await hass.config_entries.async_add(entry)
            await hass.async_block_till_done(wait_background_tasks=True)
            assert entry.state is config_entries.ConfigEntryState.LOADED
            assert not target.function and not other.local_strategy
            assert get_feeder_schedule_wrapper(target) is None
            items = er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
            print(case, "maps", len(target.local_strategy), "entities", len(items), flush=True)
            assert all(e.unique_id.startswith("tuya.demo1") for e in items)
            assert all(e.domain in ("sensor", "binary_sensor") for e in items)
            assert len(items) == (8 if case == "both" else 0)
            assert len(target.local_strategy) == (8 if has_mapping else 0)

            def states():
                return {
                    e.unique_id.removeprefix("tuya.demo1"): hass.states.get(e.entity_id).state
                    for e in items
                }

            expected = dict.fromkeys(CODES.values(), "unknown") if items else {}
            assert states() == expected
            received = {}
            # Target changes before the outlet catches up. Missing fields must persist.
            for values, results in (
                ({155: False, 164: False, 170: 2, 172: "1", 173: True,
                  174: False, 184: "2", 185: "2"},
                 {155: "off", 164: "off", 170: "2.0", 172: "1", 173: "on",
                  174: "off", 184: "2", 185: "2"}),
                ({172: "0", 173: False, 185: "4"}, {172: "0", 173: "off", 185: "4"}),
                ({170: 4, 184: "4", 164: True}, {170: "4.0", 184: "4", 164: "on"}),
                ({164: False, 155: True, 174: True}, {164: "off", 155: "on", 174: "on"}),
                ({203: 1}, {}),  # manual_feed must not affect manu_feed.
            ):
                report = [{"dpId": n, "value": v} for n, v in values.items()]
                await hass.async_add_executor_job(manager._on_device_report, target.id, report)
                await hass.async_block_till_done(wait_background_tasks=True)
                if has_mapping:
                    received.update({CODES[n]: v for n, v in values.items() if n in CODES})
                if items:
                    expected.update({CODES[n]: v for n, v in results.items()})
                assert target.status == received, target.status
                assert states() == expected, states()
            assert other.status == {"manu_cool": True}
            manager.send_commands.assert_not_called()
            print("PASS", case, "including unrelated feeder and no writes", flush=True)
    finally:
        await hass.async_stop(force=True)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O so the checks are active.")
    if len(sys.argv) == 1:
        for name in CASES:
            subprocess.run([sys.executable, "-B", __file__, name], check=True)
    elif sys.argv[1] in CASES:
        with tempfile.TemporaryDirectory(prefix="native-tuya-") as temp:
            asyncio.run(run(Path(temp), sys.argv[1]))
    else:
        raise SystemExit(f"Expected one of {CASES}")
