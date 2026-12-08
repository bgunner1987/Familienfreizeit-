"""Exact local OSM address matching. No public geocoder or town-centroid guess."""

import math
import re
import sqlite3
from pathlib import Path

from .grouping import normalized


def address_text(value):
    value = value.casefold().replace("str.", "strasse")
    return normalized(value)


def local_coordinate(gazetteer, location):
    if not Path(gazetteer).is_file():
        return None
    postal = re.search(r"\b\d{5}\b", location)
    if not postal:
        return None
    db = sqlite3.connect(Path(gazetteer).resolve().as_uri() + "?mode=ro", uri=True)
    try:
        rows = db.execute(
            "SELECT street,house,lat,lon FROM addresses WHERE postcode=? LIMIT 20000", (postal[0],)
        ).fetchall()
    finally:
        db.close()
    text = " " + address_text(location) + " "
    hits = []
    for street, house, lat, lon in rows:
        needle = " " + address_text(street + " " + house) + " "
        if needle in text and all(math.isfinite(float(v)) for v in [lat, lon]):
            hits.append((float(lat), float(lon)))
    if not hits:
        return None
    first = hits[0]
    # Separate buildings/duplicates more than about 50 m apart need manual verification.
    if any(abs(lat - first[0]) > 0.00045 or abs(lon - first[1]) > 0.00075 for lat, lon in hits):
        return {"quality": "ambiguous", "method": "local_osm_exact_address"}
    return {
        "lat": first[0],
        "lon": first[1],
        "quality": "local_osm_address",
        "method": "local_osm_exact_address",
        "evidence": "Straße, Hausnummer und PLZ stimmen mit dem lokalen OSM-Ausschnitt überein; Punkt kann Gebäudezentrum sein",
    }
