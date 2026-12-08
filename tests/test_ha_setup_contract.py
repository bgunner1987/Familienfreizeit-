"""Exercises actual setup/config-flow/coordinator functions against a documented HA contract stub.
HA Core 2026.11 requires Python >=3.14.2; Work has Python 3.12, so this is not Core validation.
"""

import asyncio
import importlib
import importlib.util
import sys
import types
from unittest.mock import AsyncMock
from .conftest import ROOT


def module(monkeypatch, name, **values):
    m = types.ModuleType(name)
    m.__dict__.update(values)
    monkeypatch.setitem(sys.modules, name, m)
    return m


class DUC:
    def __init__(self, hass, *args, **kwargs):
        self.hass = hass
        self.data = None
        self.last_update_success = False

    async def async_refresh(self):
        try:
            self.data = await self._async_update_data()
            self.last_update_success = True
        except Exception:
            self.last_update_success = False

    async def async_request_refresh(self):
        await self.async_refresh()


def setup_stubs(monkeypatch):
    for name in ["homeassistant", "homeassistant.components", "homeassistant.helpers"]:
        m = module(monkeypatch, name)
        m.__path__ = []
    module(
        monkeypatch,
        "homeassistant.components.frontend",
        add_extra_js_url=lambda h, url: h.assets.append(url),
        async_remove_panel=lambda h, p: h.removed.append(p),
    )
    panel = module(monkeypatch, "homeassistant.components.panel_custom", async_register_panel=AsyncMock())
    module(
        monkeypatch,
        "homeassistant.components.websocket_api",
        async_register_command=lambda h, c: h.commands.append(c),
        websocket_command=lambda s: lambda f: f,
        async_response=lambda f: f,
    )
    module(monkeypatch, "homeassistant.components.http", StaticPathConfig=lambda *a, **kw: (a, kw))
    module(monkeypatch, "homeassistant.helpers.aiohttp_client", async_get_clientsession=lambda h: None)
    module(monkeypatch, "homeassistant.exceptions", HomeAssistantError=RuntimeError)
    module(
        monkeypatch,
        "homeassistant.helpers.update_coordinator",
        DataUpdateCoordinator=DUC,
        UpdateFailed=type("UpdateFailed", (Exception,), {}),
    )
    module(monkeypatch, "homeassistant.core", callback=lambda f: f)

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
        TextSelectorType=types.SimpleNamespace(PASSWORD="password"),
        EntitySelector=Selector,
        EntitySelectorConfig=Selector,
    )

    class Flow:
        def __init_subclass__(cls, **kw):
            pass

        def async_show_form(self, **kw):
            return {"type": "form", **kw}

        def async_create_entry(self, **kw):
            return {"type": "create_entry", **kw}

        async def async_set_unique_id(self, uid):
            self.uid = uid

        def _abort_if_unique_id_configured(self):
            pass

    module(monkeypatch, "homeassistant.config_entries", ConfigFlow=Flow, OptionsFlow=Flow)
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
            async_unload_platforms=AsyncMock(return_value=True),
            async_reload=AsyncMock(),
        )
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

    def async_on_unload(self, fn):
        pass

    def add_update_listener(self, fn):
        return fn


async def test_setup_registers_versioned_local_assets_panel_and_services(monkeypatch):
    integration, panel = setup_stubs(monkeypatch)
    client = importlib.import_module("custom_components.familienfreizeit.client")

    async def request(self, method, path, *args, **kwargs):
        return {"items": []} if path == "/current-week" else {"jobs": []}

    monkeypatch.setattr(client.Client, "request", request)
    hass = Hass()
    entry = Entry()
    assert await integration.async_setup_entry(hass, entry)
    assert hass.assets == ["/familienfreizeit-static/familienfreizeit.js?v=0.5.2"]
    assert hass.http.async_register_static_paths.await_count == 1
    assert panel.async_register_panel.call_args.kwargs["config"]["entry_id"] == "harness-entry"
    assert ("familienfreizeit", "refresh") in hass.services.registered
    assert hass.config_entries.async_forward_entry_setups.call_args.args[1] == ["sensor", "button", "select"]
    for t in hass.tasks:
        await t
    assert await integration.async_unload_entry(hass, entry)
    assert hass.removed == ["familienfreizeit"] and not hass.services.registered


async def test_config_flow_success_auth_error_options_keep_secret(monkeypatch):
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
    options = flowmod.FamilienfreizeitOptionsFlow()
    options.hass = Hass()
    options.config_entry = Entry()
    result = await options.async_step_init({**Entry.data, "service_secret": ""})
    assert result["data"]["service_secret"] == Entry.data["service_secret"]
