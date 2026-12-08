"""Bounded complete JSON reads and privacy-safe, stable local-route diagnostics."""

import json

import aiohttp

MAX_RESPONSE_BYTES = 1_000_000
ERRORS = {
    "invalid_json": "Routingantwort ist kein vollständig lesbares gültiges JSON",
    "response_too_large": "Routingantwort überschreitet die unveränderte Grenze von 1 MB",
    "response_incomplete": "Routingantwort wurde unvollständig übertragen",
    "invalid_mime": "Routingdienst hat keine JSON-Antwort geliefert",
    "redirect": "Routingdienst meldet eine Weiterleitung; ihr wurde nicht gefolgt",
    "http_error": "Routingdienst meldet einen HTTP-Fehler",
    "invalid_response": "Routingantwort ist unvollständig oder hat ungültige Felder",
    "invalid_numeric": "Routingantwort enthält einen unplausiblen Zahlenwert",
    "no_route": "Im vorbereiteten Pkw-Straßennetz wurde keine verbindende Route gefunden",
    "no_segment": "Kein zuordenbares Pkw-Straßensegment innerhalb der vorgegebenen 100 m gefunden",
    "request_invalid": "Routingdienst konnte die Anfrage nicht verarbeiten",
    "snap_too_far": "Start oder Ziel liegt mehr als 100 m vom zugeordneten Pkw-Straßennetz entfernt",
    "no_steps": "Fähr-/Pkw-Nachweis fehlt: keine Routenschritte",
    "ferry": "Fährstrecke erkannt; keine sichere Freigabe",
    "not_driving": "Route ist nicht ausschließlich als Pkw-Fahrt belegt",
    "geometry_missing": "Keine prüfbare Routengeometrie vorhanden",
    "geometry_boundary": "Route am Kartenrand oder mit ungültiger Geometrie; keine sichere regionale Freigabe",
    "endpoint_dns": "Routing-DNS zeigt auf kein erlaubtes lokales Ziel",
    "timeout": "Zeitlimit bei der lokalen Routinganfrage erreicht",
    "unreachable": "Lokaler Routingdienst nicht erreichbar oder Verbindung fehlgeschlagen",
}
OSRM_ERRORS = {
    "NoRoute": "no_route", "NoSegment": "no_segment", "TooBig": "request_invalid",
    "InvalidUrl": "request_invalid", "InvalidService": "request_invalid",
    "InvalidVersion": "request_invalid", "InvalidOptions": "request_invalid",
    "InvalidQuery": "request_invalid", "InvalidValue": "request_invalid",
}


class RouteFailure(ValueError):
    """Never retain or display response bodies, URLs, exception text or coordinates."""

    def __init__(self, code, *, http_status=None):
        self.code = code if code in ERRORS else "invalid_response"
        self.http_status = http_status if isinstance(http_status, int) and not isinstance(http_status, bool) and 100 <= http_status <= 599 else None
        super().__init__(ERRORS[self.code])


def diagnostic(error, direction=None):
    if isinstance(error, RouteFailure):
        code, http_status = error.code, error.http_status
    else:
        http_status = None
        if isinstance(error, (json.JSONDecodeError, UnicodeDecodeError)):
            code = "invalid_json"
        elif isinstance(error, TimeoutError):
            code = "timeout"
        elif isinstance(error, aiohttp.ClientPayloadError):
            code = "response_incomplete"
        elif isinstance(error, (aiohttp.ClientError, OSError)):
            code = "unreachable"
        else:
            code = "invalid_response"
    reason = ERRORS[code]
    if http_status is not None:
        reason += f" (HTTP {http_status})"
    data = {"error_code": code, "reason": reason}
    if direction in {"outbound", "return"}:
        data["failed_direction"] = direction
        data["reason"] = ("Hinweg: " if direction == "outbound" else "Rückweg: ") + reason
    if http_status is not None:
        data["http_status"] = http_status
    return data


async def read_router_json(response):
    """StreamReader.read(n) may return just the first available part; read to EOF."""
    status = response.status
    if 300 <= status <= 399:
        raise RouteFailure("redirect", http_status=status)
    if response.content_type != "application/json":
        raise RouteFailure("invalid_mime" if status == 200 else "http_error", http_status=status)
    if response.content_length is not None and response.content_length > MAX_RESPONSE_BYTES:
        raise RouteFailure("response_too_large", http_status=status)
    body = bytearray()
    async for chunk in response.content.iter_chunked(32768):
        if len(body) + len(chunk) > MAX_RESPONSE_BYTES:
            raise RouteFailure("response_too_large", http_status=status)
        body.extend(chunk)
    try:
        data = json.loads(body)
    except (ValueError, UnicodeDecodeError, RecursionError):
        raise RouteFailure("invalid_json", http_status=status) from None
    if not isinstance(data, dict):
        raise RouteFailure("invalid_response", http_status=status)
    if status != 200:
        raw_code = data.get("code")
        code = OSRM_ERRORS.get(raw_code, "http_error") if isinstance(raw_code, str) else "http_error"
        raise RouteFailure(code, http_status=status)
    return data
