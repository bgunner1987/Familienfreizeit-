"""Private local OSRM only. Unknown, stale or ferry routes are not approved."""

import asyncio
import hashlib
import ipaddress
import json
import math
import socket
from datetime import datetime, UTC, timedelta
from urllib.parse import urlsplit

import aiohttp
from ff_core.security import PinnedResolver
from .routing_response import RouteFailure, OSRM_ERRORS, diagnostic, read_router_json

MAX_SNAP_METRES = 100
EXACT = {"source_venue", "local_osm_address", "catalog_venue"}
# Town centre / postcode centre: routable for a realistic drive time, flagged as approximate.
APPROXIMATE = {"town_center", "postcode_center"}


def local_service_url(value):
    p = urlsplit(value)
    if p.scheme not in {"http", "https"} or not p.hostname or p.username or p.password or p.query or p.fragment:
        raise ValueError("Nur lokale HTTP(S)-Routing-URL ohne Zugangsdaten/Query")
    if p.port is not None and not 1 <= p.port <= 65535:
        raise ValueError("Ungültiger lokaler Port")
    # Public routers cannot be used by setting a well-known demo address.
    try:
        addr = ipaddress.ip_address(p.hostname)
        if not (
            addr.is_loopback
            or addr in ipaddress.ip_network("10.0.0.0/8")
            or addr in ipaddress.ip_network("172.16.0.0/12")
            or addr in ipaddress.ip_network("192.168.0.0/16")
            or addr in ipaddress.ip_network("fc00::/7")
        ):
            raise ValueError("Öffentliche/Link-local-Router sind nicht zugelassen")
    except ValueError:
        if p.hostname not in {"localhost"} and not p.hostname.endswith((".local", ".internal")):
            raise ValueError("Routing nur an explizit lokaler Dienstadresse") from None
    return p


def safe_number(value, upper):
    if isinstance(value, bool):
        raise RouteFailure("invalid_numeric")
    try:
        n = float(value)
    except (TypeError, ValueError):
        raise RouteFailure("invalid_numeric") from None
    if not math.isfinite(n) or not 0 <= n <= upper:
        raise RouteFailure("invalid_numeric")
    return n


def parse_route(data):
    if not isinstance(data, dict):
        raise RouteFailure("invalid_response")
    if data.get("code") != "Ok":
        code = data.get("code")
        raise RouteFailure(OSRM_ERRORS.get(code, "invalid_response") if isinstance(code, str) else "invalid_response")
    if not data.get("routes"):
        raise RouteFailure("invalid_response")
    route = data["routes"][0]
    seconds = safe_number(route["duration"], 86400)
    metres = safe_number(route["distance"], 2_000_000)
    legs = route.get("legs", [])
    if not legs or any(not leg.get("steps") for leg in legs):
        raise RouteFailure("no_steps")
    modes = [step.get("mode") for leg in legs for step in leg["steps"]]
    if "ferry" in modes:
        raise RouteFailure("ferry")
    if any(mode != "driving" for mode in modes):
        raise RouteFailure("not_driving")
    waypoints = data.get("waypoints", [])
    if len(waypoints) != 2 or any(
        safe_number(p.get("distance", math.inf), 1_000_000) > MAX_SNAP_METRES for p in waypoints
    ):
        raise RouteFailure("snap_too_far")
    return {"seconds": seconds, "km": metres / 1000, "ferry": False}


class LocalRouter:
    def __init__(self, url, store, origin, *, manifest=None, transport=None):
        self.url = url.rstrip("/")
        self.endpoint = local_service_url(url)
        self.store, self.origin = store, origin
        self.manifest = manifest or {}
        self.transport = transport

    async def request(self, path):
        if self.transport:
            return await self.transport(path)
        host = self.endpoint.hostname
        rows = await asyncio.wait_for(
            asyncio.get_running_loop().getaddrinfo(host, self.endpoint.port or 80, type=socket.SOCK_STREAM), 5
        )
        ips = sorted({r[4][0] for r in rows})
        for value in ips:
            ip = ipaddress.ip_address(value)
            if not (
                ip.is_loopback
                or any(
                    ip in ipaddress.ip_network(n)
                    for n in (["10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"] if ip.version == 4 else ["fc00::/7"])
                )
            ):
                raise RouteFailure("endpoint_dns")
        connector = aiohttp.TCPConnector(resolver=PinnedResolver(host, ips))
        async with aiohttp.ClientSession(
            connector=connector, timeout=aiohttp.ClientTimeout(total=10), trust_env=False
        ) as session:
            async with session.get(self.url + path, allow_redirects=False) as response:
                return await read_router_json(response)

    async def calculate(self, item, *, force=False):
        coordinate = item.get("coordinate")
        if not coordinate or coordinate.get("quality") not in EXACT | APPROXIMATE:
            return {"status": "unknown", "reason": "Keine eindeutigen belegten Zielkoordinaten", "ferry": None}
        approximate = coordinate.get("quality") in APPROXIMATE
        try:
            if any(isinstance(coordinate.get(key), bool) for key in ["lat", "lon"]):
                raise ValueError("Boolesche Zielkoordinaten")
            lat, lon = float(coordinate["lat"]), float(coordinate["lon"])
            if not all(math.isfinite(v) for v in [lat, lon]) or not (-90 <= lat <= 90 and -180 <= lon <= 180):
                raise ValueError("Ungültige Zielkoordinaten")
        except (TypeError, ValueError, KeyError):
            return {"status": "unknown", "reason": "Unbrauchbare Zielkoordinaten", "ferry": None}
        if self.manifest.get("bbox"):
            left, bottom, right, top = self.manifest["bbox"]
            if any(
                not left + 0.03 < x < right - 0.03 or not bottom + 0.03 < y < top - 0.03
                for x, y in [(lon, lat), (self.origin.lon, self.origin.lat)]
            ):
                return {
                    "status": "unknown",
                    "reason": "Start/Ziel außerhalb oder zu nah am Rand des vorbereiteten Kartenausschnitts",
                    "ferry": None,
                }
        key = hashlib.sha256(
            json.dumps(
                [
                    self.url,
                    self.origin.lat,
                    self.origin.lon,
                    lat,
                    lon,
                    self.manifest.get("map_timestamp"),
                    self.manifest.get("profile_sha256"),
                    self.manifest.get("data_sha256"),
                    "both-directions-no-ferry-v1",
                ]
            ).encode()
        ).hexdigest()
        cached = self.store.cached("routes", key)
        if cached and not force:
            try:
                if datetime.now(UTC) - datetime.fromisoformat(cached["checked_at"]) < timedelta(days=7):
                    return dict(cached["data"], cache=True, approximate_destination=approximate)
            except (ValueError, TypeError):
                pass
        direction = "outbound"
        try:
            a = f"{self.origin.lon},{self.origin.lat}"
            b = f"{lon},{lat}"
            results = []
            for direction, start, end in [("outbound", a, b), ("return", b, a)]:
                response = await self.request(
                    f"/route/v1/driving/{start};{end}?overview=full&geometries=geojson&steps=true&alternatives=false&radiuses={MAX_SNAP_METRES};{MAX_SNAP_METRES}"
                )
                parsed = parse_route(response)
                if self.manifest.get("bbox"):
                    geometry = response["routes"][0].get("geometry")
                    if not isinstance(geometry, dict):
                        raise RouteFailure("geometry_missing")
                    coordinates = geometry.get("coordinates", [])
                    if len(coordinates) < 2 or any(
                        len(p) != 2
                        or not all(math.isfinite(float(v)) for v in p)
                        or not left + 0.03 < p[0] < right - 0.03
                        or not bottom + 0.03 < p[1] < top - 0.03
                        for p in coordinates
                    ):
                        raise RouteFailure("geometry_boundary")
                results.append(parsed)
            now = datetime.now(UTC).isoformat()
            result = {
                "status": "ok",
                "provider": "Lokales OSRM / OpenStreetMap",
                "outbound_seconds": results[0]["seconds"],
                "return_seconds": results[1]["seconds"],
                "roundtrip_km": round(results[0]["km"] + results[1]["km"], 3),
                "ferry": False,
                "checked_at": now,
                "map_timestamp": self.manifest.get("map_timestamp", "unbekannt"),
                "origin_label": self.origin.label,
                "approximate_origin": self.origin.source == "bleckede_approx",
                "note": "OSM-Modellzeit ohne Echtzeitverkehr; keine Echtzeit-Fährmeldung",
            }
            self.store.cache("routes", key, result, now)
            result = dict(result, approximate_destination=approximate)
            if approximate:
                result["note"] += "; Ziel nur als " + (
                    "Ortsmitte" if coordinate.get("quality") == "town_center" else "Näherungspunkt"
                ) + " bekannt"
            return result
        except (
            ValueError,
            KeyError,
            TypeError,
            AttributeError,
            IndexError,
            OSError,
            TimeoutError,
            aiohttp.ClientError,
        ) as exc:
            if cached:
                return dict(
                    cached["data"],
                    status="stale",
                    warning="Neuprüfung fehlgeschlagen; bisheriger Routenstand bleibt unverändert",
                    **diagnostic(exc, direction),
                )
            return {"status": "unknown", "ferry": None, **diagnostic(exc, direction)}


def eligible(route, item, prefs, *, now=None):
    if not route or route.get("status") != "ok" or route.get("ferry") is not False:
        return False, "Keine aktuell bestätigte fährfreie Pkw-Route"
    try:
        checked = datetime.fromisoformat(route["checked_at"])
        if checked.tzinfo is None or (now or datetime.now(UTC)) - checked > timedelta(days=14):
            return False, "Routenstand zu alt/ungültig"
        longest = max(safe_number(route["outbound_seconds"], 86400), safe_number(route["return_seconds"], 86400))
    except (ValueError, KeyError, TypeError):
        return False, "Fahrzeit/Stand unbekannt"
    # Compare raw seconds: 60 min + 1 sec must not pass because of display rounding.
    if longest <= prefs.max_minutes * 60:
        return True, "Pkw-Regel erfüllt" + (
            "; Startpunkt nur Bleckede-Näherung" if route.get("approximate_origin") else ""
        )
    reason = prefs.special_events.get(item["id"]) or prefs.special_events.get(item.get("canonical_url", ""))
    if longest <= prefs.highlight_minutes * 60 and item.get("offering_type") == "event" and reason:
        return True, "Begründeter Sonderausflug: " + reason
    return False, "Fahrzeit überschreitet die normale Grenze; keine zulässige Sonderausnahme"
