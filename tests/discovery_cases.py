"""Account and DHCP discovery scenarios for a disposable Home Assistant."""

import base64
import importlib
from types import SimpleNamespace
from unittest.mock import patch

from homeassistant import config_entries, loader
from homeassistant.components import dhcp as dhcp_component
from homeassistant.helpers import device_registry, entity_registry
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.service_info.dhcp import DhcpServiceInfo
from tinytuya import scanner

DOMAIN = "furdear_europa"


async def exercise_discovery(hass, fake_lan):
    integration = importlib.import_module(f"custom_components.{DOMAIN}")
    discovery = importlib.import_module(f"custom_components.{DOMAIN}.discovery")
    matchers = [m for m in await loader.async_get_dhcp(hass) if m["domain"] == DOMAIN]
    assert any(m.get("hostname") == "tuya*" for m in matchers)
    assert any(m.get("macaddress") == "105A17*" for m in matchers)
    flow = hass.config_entries.flow
    loaded = hass.config_entries.async_loaded_entries
    a, b = "sample-unit-000001", "sample-unit-000002"
    ips = {a: "192.0.2.10", b: "192.0.2.11"}
    devices = {
        key: SimpleNamespace(id=key, name="Kitchen", online=True,
                             product_id=discovery.PRODUCT_ID, local_key="key-" + key)
        for key in ips
    }
    other = SimpleNamespace(id="other", product_id="unrelated", local_key="unused")
    manager = SimpleNamespace(device_map={**devices, other.id: other})
    account = SimpleNamespace(unique_id="account:main", entry_id="main", runtime_data=SimpleNamespace(
        manager=manager, entry=SimpleNamespace(entry_id="main")))
    shared = SimpleNamespace(unique_id="account:shared", entry_id="shared", runtime_data=SimpleNamespace(manager=SimpleNamespace(
        device_map={a: SimpleNamespace(id=a, product_id=discovery.PRODUCT_ID, local_key="")}
    )))
    accounts = [account, shared]
    addresses = {key: {"ip": ip, "gwId": key} for key, ip in ips.items()}
    addresses[other.id] = {"ip": "192.0.2.13", "gwId": other.id}
    lans = {key: fake_lan() for key in ips}
    lans[b].plan = base64.b64encode(bytes([127, 7, 30, 4, 45, 1, 25, 1, 1])).decode()
    calls = []

    def connect(key, host, local_key):
        calls.append((key, host))
        assert local_key == "key-" + key
        if host != ips[key]:
            raise OSError("Wrong simulator address")
        return lans[key]

    def paired(domain):
        return [*accounts, *loaded(domain)] if domain == DOMAIN else loaded(domain)

    async def select_paired():
        menu = await flow.async_init(DOMAIN, context={"source": "user"})
        if "paired" not in menu["menu_options"]:
            flow.async_abort(menu["flow_id"])
            return None
        return await flow.async_configure(menu["flow_id"], {"next_step_id": "paired"})

    async def dhcp(ip):
        info = DhcpServiceInfo(ip=ip, hostname="tuya-test", macaddress="105a17000001")
        return await flow.async_init(DOMAIN, context={"source": "dhcp"}, data=info)

    with (
        patch.object(type(hass.config_entries), "async_loaded_entries", side_effect=paired),
        patch.object(scanner, "devices", return_value=addresses) as scan,
        patch.object(integration, "connect_lan", side_effect=connect),
    ):
        # Two feeders can have the same name and the same last six characters.
        alias = SimpleNamespace(id="another-000001", name="Kitchen")
        pair = {a: devices[a], alias.id: alias}
        assert discovery.display_name(devices[a], pair) != discovery.display_name(alias, pair)
        accounts.clear()
        assert (await dhcp(ips[a]))["type"] == "abort"
        assert scan.call_count == 0
        accounts.append(shared)
        assert await select_paired() is None
        accounts.insert(0, account)
        assert discovery.matching_devices(hass)[a][1].local_key == "key-" + a
        missing = await dhcp("192.0.2.13")
        assert missing["type"] == "abort" and not calls
        params = scan.call_args.kwargs
        assert set(params["wantids"]) == {a, b}
        assert not params["poll"] and not params["forcescan"]
        assert not any("key" in item for item in params["tuyadevices"])

        manager.device_map.pop(b)
        single = await select_paired()
        assert single["step_id"] == "confirm" and not single["data_schema"].schema
        assert single["description_placeholders"]["host"] == ips[a]
        flow.async_abort(single["flow_id"])
        manager.device_map[b] = devices[b]

        choice = await select_paired()
        assert choice["step_id"] == "paired"
        assert set(next(iter(choice["data_schema"].schema.values())).container) == {a, b}
        selected = await flow.async_configure(choice["flow_id"], {"device_id": b})
        assert selected["step_id"] == "confirm"
        assert selected["description_placeholders"]["host"] == ips[b]
        flow.async_abort(choice["flow_id"])
        assert not calls

        # Drive Home Assistant's DHCP matcher, without starting real network watchers.
        data = dhcp_component.DHCPData(
            integration_matchers=dhcp_component.async_index_integration_matchers(matchers)
        )
        watcher = dhcp_component.WatcherBase(hass, data)
        watcher.async_process_client(ips[a], "camera", "105a17000001")
        await hass.async_block_till_done(wait_background_tasks=True)
        active = flow.async_progress_by_handler(DOMAIN)
        assert len(active) == 1, active
        found = active[0]
        assert found["step_id"] == "confirm" and found["context"]["unique_id"] == a
        repeat = await dhcp(ips[a])
        assert repeat["type"] == "abort" and not calls
        assert scan.call_count == 1
        # Existing flows must not be duplicated when another Tuya entry loads.
        finder = discovery.get_discovery(hass)
        # A later Tuya login should offer the second unit without another DHCP event.
        late = config_entries.ConfigEntry(
            domain=DOMAIN, title="Simulator", data={}, options={}, version=1, minor_version=1,
            source="user", unique_id="account:synthetic", discovery_keys={}, subentries_data=(),
            state=config_entries.ConfigEntryState.LOADED,
        )
        async_dispatcher_send(
            hass, config_entries.SIGNAL_CONFIG_ENTRY_CHANGED,
            config_entries.ConfigEntryChange.UPDATED, late,
        )
        await hass.async_block_till_done(wait_background_tasks=True)
        active = flow.async_progress_by_handler(DOMAIN)
        assert len(active) == 2, active
        second = next(f for f in active if f["context"]["unique_id"] == b)
        assert second["step_id"] == "confirm"
        assert not calls
        # The only schedule packet arrives during the read-only pairing check.
        first = await flow.async_configure(found["flow_id"], {})
        assert first["type"] == "create_entry", first
        await hass.async_block_till_done()
        entry_a = first["result"]
        assert entry_a.unique_id == a and dict(entry_a.data) == {"host": ips[a], "account_id": "main", "local_key": "key-" + a}
        assert entry_a.state is config_entries.ConfigEntryState.LOADED

        with patch.object(lans[b], "status", return_value={"devId": a, "dps": lans[a].dps}):
            wrong = await flow.async_configure(second["flow_id"], {})
        assert wrong["errors"]["base"] == "cannot_connect", wrong
        assert not hass.config_entries.async_entry_for_domain_unique_id(DOMAIN, b)
        conflict = await flow.async_configure(second["flow_id"], {"host": ips[a]})
        assert conflict["errors"]["base"] == "host_in_use"
        retry = await flow.async_configure(second["flow_id"], {})
        assert retry["step_id"] == "confirm"
        result = await flow.async_configure(second["flow_id"], {})
        assert result["type"] == "create_entry", result
        entry_b = result["result"]
        await hass.async_block_till_done()
        assert entry_b.unique_id == b and entry_b.data["host"] == ips[b]
        assert entry_b.state is config_entries.ConfigEntryState.LOADED
        assert entry_a.title != entry_b.title
        assert entry_a.runtime_data._plan_store.key != entry_b.runtime_data._plan_store.key
        registry = entity_registry.async_get(hass)
        device_ids = set()
        all_ids = set()
        for entry, tray in [(entry_a, 2), (entry_b, 4)]:
            items = entity_registry.async_entries_for_config_entry(registry, entry.entry_id)
            assert len(items) == 25 and len({e.device_id for e in items}) == 1
            device_ids.add(items[0].device_id)
            device = device_registry.async_get(hass).async_get(items[0].device_id)
            assert device.name == entry.title, (device.name, entry.title)
            assert all(e.unique_id.startswith(entry.unique_id + "_") for e in items)
            all_ids.update(e.entity_id for e in items)
            plan = next(e for e in items if e.unique_id.endswith("_meal_plan"))
            assert hass.states.get(plan.entity_id).attributes["plans"][0]["tray"] == tray
        assert len(device_ids) == 2 and len(all_ids) == 50
        assert not finder.initial_reports
        assert not lans[a].writes and not lans[b].writes
        await entry_b.runtime_data.async_set_dp("173", False)
        assert not lans[a].writes and lans[b].writes == [("173", False)]
        duplicate = await select_paired()
        assert duplicate is None
        assert (await dhcp(ips[a]))["type"] == "abort"
        await finder.async_suggest(hass)
        await hass.async_block_till_done(wait_background_tasks=True)
        assert not flow.async_progress_by_handler(DOMAIN)
        # Blocked UDP must not cause an unfiltered scan or auto-add.
        with patch.object(scanner, "devices", side_effect=OSError("blocked")):
            assert await finder.addresses({a, b}, retry=True) == {}
        with patch.object(scanner, "devices", return_value={
            a: {"ip": ips[a], "gwId": b}, b: {"ip": "127.0.0.1"},
        }):
            assert await finder.addresses({a, b}, retry=True) == {}
        with patch.object(scanner, "devices", return_value={
            a: {"ip": ips[a]}, b: {"ip": ips[a]},
        }):
            assert await finder.addresses({a, b}, retry=True) == {}
        for entry in (entry_a, entry_b):
            assert await hass.config_entries.async_unload(entry.entry_id)
    print("PASS DHCP, selector, confirmation, duplicate prevention, wrong device, "
          "IP conflict, retry and two independent feeders with 50 entities")
