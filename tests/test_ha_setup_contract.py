"""Exercises actual setup/config-flow/coordinator functions against a documented HA contract stub.
This runs without Home Assistant installed. The tests against the real Core are in tests_ha/.
"""

import asyncio
from datetime import UTC, datetime
import importlib
import importlib.util
import sys
import types
from unittest.mock import AsyncMock
from .conftest import ROOT

PLATFORM = types.SimpleNamespace(BUTTON="button", SELECT="select", SENSOR="sensor")
STATE = types.SimpleNamespace(NOT_LOADED="not_loaded", SETUP_IN_PROGRESS="setup_in_progress")


class HassKey(str):
    def __class_getitem__(cls, item):
        return cls


class Registry:
    def async_get_device_by_identifier(self, *args):
        return None


def module(monkeypatch, name, **values):
    m = types.ModuleType(name)
    m.__dict__.update(values)
    monkeypatch.setitem(sys.modules, name, m)
    return m


class DUC:
    def __class_getitem__(cls, item):
        return cls

    def __init__(self, hass, *args, config_entry=None, **kwargs):
        self.hass = hass
        self.config_entry = config_entry
        self.data = None
        self.last_update_success = False

    async def async_refresh(self):
        try:
            self.data = await self._async_update_data()
            self.last_update_success = True
        except Exception:
            self.last_update_success = False

    async def async_config_entry_first_refresh(self):
        self.data = await self._async_update_data()
        self.last_update_success = True

    async def async_request_refresh(self):
        await self.async_refresh()


class Generic:
    def __class_getitem__(cls, item):
        return cls


def setup_stubs(monkeypatch):
    for name in ["homeassistant", "homeassistant.components", "homeassistant.helpers"]:
        m = module(monkeypatch, name)
        m.__path__ = []
    module(
        monkeypatch,
        "homeassistant.components.frontend",
        add_extra_js_url=lambda h, url: h.assets.append(url),
        remove_extra_js_url=lambda h, url: h.assets.remove(url),
        async_panel_exists=lambda h, p: False,
        async_remove_panel=lambda h, p: h.removed.append(p),
    )
    panel = module(monkeypatch, "homeassistant.components.panel_custom", async_register_panel=AsyncMock())
    module(
        monkeypatch,
        "homeassistant.components.websocket_api",
        async_register_command=lambda h, c: h.commands.append(c),
        websocket_command=lambda s: lambda f: f,
        async_response=lambda f: f,
        ActiveConnection=object,
    )
    module(monkeypatch, "homeassistant.components.http", StaticPathConfig=lambda *a, **kw: (a, kw))
    module(monkeypatch, "homeassistant.helpers.aiohttp_client", async_get_clientsession=lambda h: None)
    module(
        monkeypatch,
        "homeassistant.exceptions",
        HomeAssistantError=RuntimeError,
        ServiceValidationError=RuntimeError,
        ConfigEntryAuthFailed=RuntimeError,
    )
    module(monkeypatch, "homeassistant.const", Platform=PLATFORM, STATE_UNAVAILABLE="unavailable")
    module(monkeypatch, "homeassistant.helpers.typing", ConfigType=dict)
    module(monkeypatch, "homeassistant.helpers.config_validation", config_entry_only_config_schema=lambda d: None)
    module(monkeypatch, "homeassistant.helpers.device_registry", async_get=lambda h: Registry())
    module(
        monkeypatch,
        "homeassistant.helpers.issue_registry",
        IssueSeverity=types.SimpleNamespace(WARNING="warning"),
        async_create_issue=lambda *a, **kw: None,
        async_delete_issue=lambda *a: None,
    )
    module(
        monkeypatch,
        "homeassistant.helpers.service",
        async_register_admin_service=lambda h, *a, **kw: h.services.async_register(*a, **kw),
    )
    module(monkeypatch, "homeassistant.util").__path__ = []
    module(monkeypatch, "homeassistant.util.dt", utcnow=lambda: datetime.now(UTC))
    module(monkeypatch, "homeassistant.util.hass_dict", HassKey=HassKey)
    module(
        monkeypatch,
        "homeassistant.helpers.update_coordinator",
        DataUpdateCoordinator=DUC,
        UpdateFailed=type("UpdateFailed", (Exception,), {}),
        UpdateFailedUnreachable=type("UpdateFailedUnreachable", (Exception,), {}),
    )
    module(monkeypatch, "homeassistant.core", callback=lambda f: f, HomeAssistant=object, ServiceCall=object)

    class Selector:
        def __init__(self, *a, **k):
            pass

        def __call__(self, v):
            return v

    module(
        monkeypatch,
        "homeassistant.helpers.selector",
        TextSelector=Selector,
        TextSelectorConfig=Selector,
        TextSelectorType=types.SimpleNamespace(PASSWORD="password", URL="url"),
        EntitySelector=Selector,
        EntitySelectorConfig=Selector,
        SelectSelector=Selector,
        SelectSelectorConfig=Selector,
    )

    class Flow:
        def __init_subclass__(cls, **kw):
            pass

        def async_show_form(self, **kw):
            return {"type": "form", **kw}

        def async_create_entry(self, **kw):
            return {"type": "create_entry", **kw}

        def add_suggested_values_to_schema(self, schema, values):
            return schema

        async def async_set_unique_id(self, uid, **kw):
            self.uid = self.unique_id = uid

        def _get_reconfigure_entry(self):
            return self.entry

        def async_update_reload_and_abort(self, entry, **kw):
            return {"type": "abort", **kw}

        def _abort_if_unique_id_configured(self):
            pass

    module(
        monkeypatch,
        "homeassistant.config_entries",
        ConfigEntry=Generic,
        ConfigEntryState=STATE,
        ConfigFlow=Flow,
        ConfigFlowResult=dict,
        OptionsFlowWithReload=Flow,
    )
    pkg = types.ModuleType("custom_components")
    pkg.__path__ = [str(ROOT / "custom_components")]
    monkeypatch.setitem(sys.modules, "custom_components", pkg)
    # Reload real integration modules so coordinator/config-flow inherit these stubs only.
    for name in list(sys.modules):
        if name.startswith("custom_components.familienfreizeit"):
            monkeypatch.delitem(sys.modules, name)
    spec = importlib.util.spec_from_file_location(
        "custom_components.familienfreizeit",
        ROOT / "custom_components/familienfreizeit/__init__.py",
        submodule_search_locations=[str(ROOT / "custom_components/familienfreizeit")],
    )
    integration = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, integration)
    spec.loader.exec_module(integration)
    return integration, panel


class Services:
    def __init__(self):
        self.registered = {}

    def has_service(self, domain, name):
        return (domain, name) in self.registered

    def async_register(self, domain, name, fn, **kwargs):
        self.registered[domain, name] = fn

    def async_remove(self, domain, name):
        self.registered.pop((domain, name), None)


class Hass:
    def __init__(self):
        self.data = {}
        self.assets = []
        self.commands = []
        self.removed = []
        self.services = Services()
        self.http = types.SimpleNamespace(async_register_static_paths=AsyncMock())
        self.states = types.SimpleNamespace(get=lambda name: None)
        self.config_entries = types.SimpleNamespace(
            async_forward_entry_setups=AsyncMock(),
            async_unload_platforms_or_raise=AsyncMock(),
        )
        self.loop = types.SimpleNamespace(call_soon=lambda fn: fn())
        self.tasks = []

    def async_create_task(self, coro):
        task = asyncio.create_task(coro)
        self.tasks.append(task)
        return task


class Entry:
    entry_id = "harness-entry"
    data = {
        "backend_url": "http://127.0.0.1:8766",
        "service_secret": "test-only-in-memory-never-production",
        "home_zone": "zone.home",
    }
    options = {}
    unique_id = "test-instance"
    state = STATE.SETUP_IN_PROGRESS

    def async_on_state_change(self, fn):
        self.listener = fn
        return lambda: None


async def test_setup_registers_versioned_local_assets_panel_and_services(monkeypatch):
    integration, panel = setup_stubs(monkeypatch)
    client = importlib.import_module("custom_components.familienfreizeit.client")

    async def request(self, method, path, *args, **kwargs):
        return {"items": []} if path == "/current-week" else {"jobs": []}

    monkeypatch.setattr(client.Client, "request", request)
    hass = Hass()
    entry = Entry()
    assert await integration.async_setup(hass, {})
    await integration.async_setup_entry(hass, entry)
    assert hass.assets == ["/familienfreizeit-static/familienfreizeit.js?v=0.6.0"]
    assert hass.http.async_register_static_paths.await_count == 1
    assert panel.async_register_panel.call_args.kwargs["config"]["entry_id"] == "harness-entry"
    assert ("familienfreizeit", "refresh") in hass.services.registered
    assert hass.config_entries.async_forward_entry_setups.call_args.args[1] == ["button", "select", "sensor"]
    for t in hass.tasks:
        await t
    await integration.async_unload_entry(hass, entry)
    entry.state = STATE.NOT_LOADED
    entry.listener()
    # The action stays registered: it reports a missing entry itself.
    assert hass.removed == ["familienfreizeit"] and not hass.assets and len(hass.services.registered) == 1


async def test_config_flow_success_auth_error_reconfigure_keeps_secret(monkeypatch):
    setup_stubs(monkeypatch)
    flowmod = importlib.import_module("custom_components.familienfreizeit.config_flow")

    async def request(self, *args, **kwargs):
        return {"api_version": 1, "instance_id": "test-instance"}

    monkeypatch.setattr(flowmod.Client, "request", request)
    flow = flowmod.FamilienfreizeitConfigFlow()
    flow.hass = Hass()
    result = await flow.async_step_user(dict(Entry.data))
    assert result["type"] == "create_entry" and flow.uid == "test-instance"

    async def fail(*args, **kwargs):
        raise flowmod.BackendError("Denied", 401)

    monkeypatch.setattr(flowmod.Client, "request", fail)
    result = await flow.async_step_user(dict(Entry.data))
    assert result["errors"]["base"] == "invalid_auth"
    monkeypatch.setattr(flowmod.Client, "request", request)
    # The connection moved from the options to the reconfigure flow.
    flow.entry = Entry()
    result = await flow.async_step_reconfigure({**Entry.data, "service_secret": ""})
    assert result["data_updates"]["service_secret"] == Entry.data["service_secret"]
    options = flowmod.FamilienfreizeitOptionsFlow()
    result = await options.async_step_init({"home_zone": "zone.home", "mode": "adults"})
    assert result["data"]["mode"] == "adults"
