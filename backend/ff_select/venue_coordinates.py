"""Reuse venue evidence only for exactly matching complete addresses; no geocoder."""

import math
import re
from datetime import datetime, UTC, timedelta
from typing import Any

from .geocoding import address_text


def venue_key(location):
    text = address_text(location)
    without_postcode = re.sub(r"\b\d{5}\b", "", text)
    if not re.search(r"\b\d{5}\b", text) or not re.search(r"\b\d{1,4}[a-z]?\b", without_postcode):
        return None
    return text if len(text.split()) >= 5 else None


def evidence_point(item, now):
    coord = item.get("coordinate") or {}
    if coord.get("quality") != "source_venue" or coord.get("inherited_from") or item.get("detail_stale"):
        return None
    try:
        checked = datetime.fromisoformat(coord["checked_at"])
        if checked.tzinfo is None or not -timedelta(minutes=5) <= now - checked <= timedelta(days=3):
            return None
        values = [coord["lat"], coord["lon"]]
        if any(isinstance(v, bool) for v in values):
            return None
        lat, lon = map(float, values)
        if not all(math.isfinite(v) for v in [lat, lon]) or not (-90 <= lat <= 90 and -180 <= lon <= 180):
            return None
        if not isinstance(coord.get("url"), str) or not coord["url"].startswith(("http://", "https://")):
            return None
    except (KeyError, TypeError, ValueError):
        return None
    return lat, lon


def distance_metres(a, b):
    x = math.radians(a[0] - b[0])
    y = math.radians(a[1] - b[1])
    h = math.sin(x / 2) ** 2 + math.cos(math.radians(a[0])) * math.cos(math.radians(b[0])) * math.sin(y / 2) ** 2
    return 6371000 * 2 * math.asin(min(1, math.sqrt(h)))


def reuse_venue_coordinates(items, *, now=None):
    """Copy coordinates and provenance, never event dates, price, suitability or route."""
    now = now or datetime.now(UTC)
    groups: dict[str, list[dict[str, Any]]] = {}
    for item in items:
        key = venue_key(item.get("location", ""))
        if key:
            groups.setdefault(key, []).append(item)
    reused, conflicts = 0, 0
    for group in groups.values():
        donors = [(i, evidence_point(i, now)) for i in group]
        donors = sorted([(i, point) for i, point in donors if point is not None], key=lambda p: p[0]["id"])
        if not donors:
            continue
        if any(distance_metres(a[1], b[1]) > 30 for a in donors for b in donors):
            conflicts += 1
            for item in group:
                if not item.get("coordinate"):
                    item["coordinate_note"] = "Widersprüchliche Quellkoordinaten am gleichen Ort; keine Übernahme"
            continue
        donor, _ = donors[0]
        for item in group:
            if item.get("coordinate"):
                continue
            item["coordinate"] = dict(
                donor["coordinate"],
                method="exact_complete_venue_reuse",
                inherited_from=donor["id"],
                evidence="Vollständiger Veranstaltungsort mit Hausnummer und PLZ stimmt exakt überein; nur Ort übernommen",
            )
            item["coordinate_note"] = "Zielkoordinaten aus anderem Angebot am exakt gleichen Veranstaltungsort; Quellenstand beibehalten"
            reused += 1
    return {"reused": reused, "conflicting_venues": conflicts}
