import json
import pytest
from .ha_harness import load_bridge, Connection, Hass, Coordinator
from .conftest import ROOT


@pytest.mark.parametrize(
    "method,path,admin,result",
    [
        ("GET", "/current-week", False, True),
        ("GET", "/sources", False, False),
        ("GET", "/sources", True, True),
        ("PUT", "/items/" + "a" * 32 + "/rating", False, True),
        ("POST", "/items/" + "a" * 32 + "/visit", False, True),
        ("POST", "/refresh", False, False),
        ("POST", "/refresh", True, True),
        ("GET", "//evil.example", True, False),
        ("GET", "/../../secrets", True, False),
        ("GET", "/preferences", False, False),
        ("PUT", "/catalog/" + "a" * 32, True, True),
        ("GET", "/history", False, True),
        ("DELETE", "/items/" + "a" * 32 + "/visit", False, False),
    ],
)
def test_bridge_allowlist(method, path, admin, result):
    bridge = load_bridge()
    assert bridge.allowed(method, path, admin) is result


async def test_real_bridge_routes_without_exposing_secret():
    bridge = load_bridge()

    class FakeClient:
        calls = []

        async def request(self, *args, **kwargs):
            self.calls.append((args, kwargs))
            return {"status": "saved"}

    c = FakeClient()
    co = Coordinator(c)
    hass = Hass(co)
    conn = Connection(False)
    msg = {
        "id": 1,
        "entry_id": "harness-entry",
        "method": "PUT",
        "path": "/items/" + "a" * 32 + "/rating",
        "body": {"stars": 4},
    }
    await bridge.ws_request(hass, conn, msg)
    assert conn.result == {"status": "saved"} and c.calls[0][1]["admin"] is False and co.refreshes == 1
    conn = Connection(False)
    msg.update(method="GET", path="/sources")
    await bridge.ws_request(hass, conn, msg)
    assert conn.error["code"] == "unauthorized" and len(c.calls) == 1


def test_manifest_translation_asset_validation():
    root = ROOT / "custom_components/familienfreizeit"
    m = json.loads((root / "manifest.json").read_text())
    assert m["domain"] == "familienfreizeit" and m["config_flow"] is True and m["version"] == "0.6.0"
    assert m["issue_tracker"] == m["documentation"] + "/issues" and not m["requirements"]
    assert (root / "frontend/familienfreizeit.js").stat().st_size > 10000
    for language in ["de", "en"]:
        tr = json.loads((root / "translations" / f"{language}.json").read_text())
        assert set(tr["config"]["step"]["user"]["data"]) == {
            "backend_url",
            "service_secret",
            "home_zone",
            "weather_entity",
            "mode",
        }


def test_runtime_is_self_contained():
    for file in (ROOT / "custom_components/familienfreizeit").glob("*.py"):
        assert "from backend" not in file.read_text()
