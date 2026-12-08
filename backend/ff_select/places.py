"""Approximate places for drive-time estimates when no exact venue coordinate exists.

Coordinates are town centres (rounded, about 1 km accuracy). They are only used to
estimate a drive time or to ask the local router for a town-centre route. Results
built from them are always labelled as approximate in the UI.
"""

import math
import re

from .grouping import normalized

# name (normalized) -> (lat, lon, label)
TOWNS = {
    "bleckede": (53.2876, 10.7340, "Bleckede"),
    "luneburg": (53.2509, 10.4142, "Lüneburg"),
    "lueneburg": (53.2509, 10.4142, "Lüneburg"),
    "adendorf": (53.2826, 10.4456, "Adendorf"),
    "reppenstedt": (53.2493, 10.3527, "Reppenstedt"),
    "bardowick": (53.2936, 10.3895, "Bardowick"),
    "scharnebeck": (53.2930, 10.5046, "Scharnebeck"),
    "rullstorf": (53.2900, 10.5300, "Rullstorf"),
    "echem": (53.3289, 10.5292, "Echem"),
    "ludersburg": (53.3197, 10.5735, "Lüdersburg"),
    "hohnstorf": (53.3640, 10.5630, "Hohnstorf (Elbe)"),
    "artlenburg": (53.3720, 10.4920, "Artlenburg"),
    "brietlingen": (53.3352, 10.4497, "Brietlingen"),
    "neetze": (53.2666, 10.6283, "Neetze"),
    "barendorf": (53.2290, 10.5240, "Barendorf"),
    "reinstorf": (53.2286, 10.5684, "Reinstorf"),
    "thomasburg": (53.2400, 10.6580, "Thomasburg"),
    "dahlenburg": (53.1850, 10.7330, "Dahlenburg"),
    "nahrendorf": (53.1750, 10.8130, "Nahrendorf"),
    "tosterglope": (53.2160, 10.8430, "Tosterglope"),
    "alt garge": (53.2632, 10.8018, "Alt Garge (Bleckede)"),
    "barskamp": (53.2590, 10.7020, "Barskamp (Bleckede)"),
    "neu darchau": (53.2300, 10.8840, "Neu Darchau"),
    "amt neuhaus": (53.2830, 10.9330, "Amt Neuhaus"),
    "neu bleckede": (53.3040, 10.7520, "Neu Bleckede"),
    "hitzacker": (53.1520, 11.0440, "Hitzacker"),
    "dannenberg": (53.0960, 11.0920, "Dannenberg (Elbe)"),
    "gohrde": (53.1197, 10.8275, "Göhrde"),
    "bad bevensen": (53.0790, 10.5830, "Bad Bevensen"),
    "uelzen": (52.9650, 10.5580, "Uelzen"),
    "ebstorf": (53.0270, 10.4140, "Ebstorf"),
    "bienenbuttel": (53.1430, 10.4870, "Bienenbüttel"),
    "amelinghausen": (53.1240, 10.2150, "Amelinghausen"),
    "embsen": (53.1760, 10.3500, "Embsen"),
    "melbeck": (53.1830, 10.4030, "Melbeck"),
    "deutsch evern": (53.1920, 10.4300, "Deutsch Evern"),
    "wendisch evern": (53.2140, 10.4680, "Wendisch Evern"),
    "radbruch": (53.3150, 10.2860, "Radbruch"),
    "winsen": (53.3580, 10.2120, "Winsen (Luhe)"),
    "geesthacht": (53.4370, 10.3790, "Geesthacht"),
    "lauenburg": (53.3740, 10.5590, "Lauenburg/Elbe"),
    "boizenburg": (53.3810, 10.7220, "Boizenburg/Elbe"),
    "tespe": (53.3940, 10.4180, "Tespe"),
    "marschacht": (53.4060, 10.3700, "Marschacht"),
    "handorf": (53.3420, 10.3540, "Handorf"),
    "vogelsen": (53.2730, 10.3550, "Vögelsen"),
    "mechtersen": (53.2830, 10.2990, "Mechtersen"),
    "kirchgellersen": (53.2310, 10.2930, "Kirchgellersen"),
    "westergellersen": (53.2250, 10.2420, "Westergellersen"),
    "salzhausen": (53.2230, 10.1680, "Salzhausen"),
    "bispingen": (53.0830, 9.9970, "Bispingen"),
    "soltau": (52.9860, 9.8430, "Soltau"),
    "lubtheen": (53.3040, 11.0820, "Lübtheen"),
    "dömitz": (53.1410, 11.2510, "Dömitz"),
    "domitz": (53.1410, 11.2510, "Dömitz"),
}

# Rough course of the Elbe (west -> east). Points north of it are across the river
# when seen from Bleckede/Lüneburg (crossing via Lauenburg bridge or a ferry).
ELBE = [
    (53.428, 10.373),
    (53.400, 10.420),
    (53.380, 10.490),
    (53.372, 10.555),
    (53.360, 10.620),
    (53.355, 10.690),
    (53.300, 10.737),
    (53.270, 10.800),
    (53.236, 10.885),
    (53.190, 10.950),
    (53.156, 11.040),
    (53.137, 11.250),
]


def haversine_km(lat1, lon1, lat2, lon2):
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def north_of_elbe(lat, lon):
    if lon < ELBE[0][1] or lon > ELBE[-1][1]:
        return False
    for (lat_a, lon_a), (lat_b, lon_b) in zip(ELBE, ELBE[1:]):
        if lon_a <= lon <= lon_b:
            river = lat_a + (lat_b - lat_a) * (lon - lon_a) / (lon_b - lon_a)
            return lat > river
    return False


def town_for(location):
    """Find a known town name inside a free-text location. Longest match wins."""
    text = " " + normalized(location or "") + " "
    best = None
    for key, value in TOWNS.items():
        needle = " " + normalized(key) + " "
        if needle in text and (best is None or len(key) > len(best[0])):
            best = (key, value)
    if not best:
        return None
    lat, lon, label = best[1]
    return {
        "lat": lat,
        "lon": lon,
        "quality": "town_center",
        "method": "ortsmitte_tabelle",
        "label": label,
        "evidence": "Ortsname '" + label + "' im Veranstaltungsort erkannt; Punkt ist die Ortsmitte",
    }


def postcode_center(gazetteer, location):
    """Average of all local OSM addresses with the postcode found in the location."""
    import sqlite3
    from pathlib import Path

    postal = re.search(r"\b\d{5}\b", location or "")
    if not postal or not gazetteer or not Path(gazetteer).is_file():
        return None
    db = sqlite3.connect(Path(gazetteer).resolve().as_uri() + "?mode=ro", uri=True)
    try:
        row = db.execute(
            "SELECT AVG(lat),AVG(lon),COUNT(*) FROM addresses WHERE postcode=?", (postal[0],)
        ).fetchone()
    except sqlite3.Error:
        return None
    finally:
        db.close()
    if not row or not row[2] or row[0] is None:
        return None
    return {
        "lat": float(row[0]),
        "lon": float(row[1]),
        "quality": "postcode_center",
        "method": "plz_mittelpunkt_lokal",
        "evidence": f"Mittelpunkt von {row[2]} lokalen Adressen der PLZ {postal[0]}",
    }


def estimate_route(origin, coordinate, now_iso):
    """Straight-line based estimate. Never claims to be a verified route."""
    try:
        lat, lon = float(coordinate["lat"]), float(coordinate["lon"])
    except (KeyError, TypeError, ValueError):
        return None
    if not all(math.isfinite(v) for v in (lat, lon)):
        return None
    km = haversine_km(origin.lat, origin.lon, lat, lon)
    road_km = km * 1.35
    minutes = road_km / 55 * 60 + 4
    crossing = north_of_elbe(lat, lon) != north_of_elbe(origin.lat, origin.lon)
    if crossing:
        minutes += 15
    seconds = round(minutes * 60)
    return {
        "status": "estimated",
        "provider": "Schätzung (Luftlinie × 1,35, Ø 55 km/h)",
        "outbound_seconds": seconds,
        "return_seconds": seconds,
        "roundtrip_km": round(road_km * 2, 1),
        "ferry": None,
        "elbe_crossing": crossing,
        "approximate": True,
        "checked_at": now_iso,
        "note": (
            "Grobe Schätzung ohne Router"
            + ("; Elbquerung nötig (Fähre oder Brücke Lauenburg/Dömitz) – Zeiten prüfen" if crossing else "")
        ),
    }
