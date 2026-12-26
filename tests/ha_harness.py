"""Minimal HA API harness, explicitly not a running Home Assistant Core instance."""

from dataclasses import dataclass
import importlib
import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def load_bridge():
    # Import the real bridge module without executing integration setup in this harness.
    for name in ["homeassistant", "homeassistant.components"]:
        if name not in sys.modules:
            m = types.ModuleType(name)
            m.__path__ = []
            sys.modules[name] = m
    ws = types.ModuleType("homeassistant.components.websocket_api")
    ws.websocket_command = lambda schema: lambda fn: fn
    ws.async_response = lambda fn: fn
    ws.ActiveConnection = Connection
    sys.modules[ws.__name__] = ws
    core = types.ModuleType("homeassistant.core")
    core.HomeAssistant = Hass
    const = types.ModuleType("homeassistant.const")
    const.Platform = types.SimpleNamespace(BUTTON="button", SELECT="select", SENSOR="sensor")
    sys.modules.update({core.__name__: core, const.__name__: const})
    for name, path in [
        ("custom_components", ROOT / "custom_components"),
        ("custom_components.familienfreizeit", ROOT / "custom_components/familienfreizeit"),
    ]:
        m = types.ModuleType(name)
        m.__path__ = [str(path)]
        sys.modules[name] = m
    return importlib.import_module("custom_components.familienfreizeit.websocket")


@dataclass
class User:
    is_admin: bool


class Connection:
    def __init__(self, admin=True):
        self.user = User(admin)
        self.result = None
        self.error = None

    def send_result(self, msg_id, result):
        self.result = result

    def send_error(self, msg_id, code, message):
        self.error = {"code": code, "message": message}


class Coordinator:
    def __init__(self, client):
        self.client = client
        self.refreshes = 0

    async def async_request_refresh(self):
        self.refreshes += 1


class Hass:
    def __init__(self, coordinator):
        entry = types.SimpleNamespace(entry_id="harness-entry", runtime_data=coordinator)
        self.config_entries = types.SimpleNamespace(async_loaded_entries=lambda domain: [entry])
