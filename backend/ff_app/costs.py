"""Explainable family totals; unknown components remain unknown."""

from datetime import date


def age_years(born: date, on: date):
    def birthday(year):
        try:
            return born.replace(year=year)
        except ValueError:
            return date(year, 3, 1)

    years = on.year - born.year - (on < birthday(on.year))
    anniversary, following = birthday(born.year + years), birthday(born.year + years + 1)
    return years + (on - anniversary).days / (following - anniversary).days


def eur(value):
    return f"{value:.2f}".replace(".", ",") + " €"


VEHICLES = {"combustion": "Verbrenner", "electric": "Elektroauto"}


def trip_options(route, prefs):
    """Trip energy cost for every configured vehicle (combustion and/or electric)."""
    km = (route or {}).get("roundtrip_km")
    if km is None:
        return []
    estimated = " (Strecke geschätzt)" if route.get("status") == "estimated" else ""
    options = []
    fuel_l, fuel_eur = getattr(prefs, "fuel_l_per_100km", None), getattr(prefs, "fuel_eur_per_l", None)
    if fuel_l is not None and fuel_eur is not None:
        options.append(
            {
                "vehicle": "combustion",
                "label": VEHICLES["combustion"],
                "eur": round(km / 100 * fuel_l * fuel_eur, 2),
                "basis": f"{km:.1f} km{estimated} × {fuel_l} l/100 km × {fuel_eur} €/l",
            }
        )
    kwh, kwh_eur = getattr(prefs, "energy_kwh_per_100km", None), getattr(prefs, "electricity_eur_per_kwh", None)
    if kwh is not None and kwh_eur is not None:
        options.append(
            {
                "vehicle": "electric",
                "label": VEHICLES["electric"],
                "eur": round(km / 100 * kwh * kwh_eur, 2),
                "basis": f"{km:.1f} km{estimated} × {kwh} kWh/100 km × {kwh_eur} €/kWh",
            }
        )
    return options


def family_cost(price, prefs, on, mode, route=None):
    people = [m for m in prefs.members if m.role == "adult" or mode != "adults"]
    parts, unknown, admission = [], [], 0.0
    if price.get("free") and price.get("evidence") and price.get("url"):
        parts.append({"name": "Eintritt Familie", "eur": 0, "basis": price["evidence"]})
    elif (
        price.get("family") is not None
        and price.get("family_covers")
        == f"{sum(m.role == 'adult' for m in people)}+{sum(m.role == 'child' for m in people)}"
    ):
        admission = price["family"]
        parts.append({"name": "Familienticket", "eur": admission, "basis": price["evidence"]})
    else:
        for member in people:
            age = age_years(member.birth_date, on)
            amount = None
            if member.role == "adult":
                amount = price.get("adult")
            elif price.get("child_free_under") is not None and age < price["child_free_under"]:
                amount = 0
            elif price.get("child") is not None and price.get("child_under") is not None and age < price["child_under"]:
                amount = price["child"]
            if amount is None:
                unknown.append("Eintritt " + member.label)
            else:
                admission += amount
                parts.append({"name": "Eintritt " + member.label, "eur": amount, "basis": price.get("evidence", "")})
    admission_known = not any(p.startswith("Eintritt") for p in unknown)
    total = admission
    if price.get("parking") is not None:
        total += price["parking"]
        parts.append({"name": "Parken", "eur": price["parking"], "basis": price.get("evidence", "")})
    else:
        unknown.append("Parken")
    options = trip_options(route, prefs)
    chosen = next((o for o in options if o["vehicle"] == getattr(prefs, "vehicle", "combustion")), None)
    chosen = chosen or (options[0] if options else None)
    if chosen:
        fuel = chosen["eur"]
        total += fuel
        parts.append(
            {
                "name": ("Strom" if chosen["vehicle"] == "electric" else "Kraftstoff")
                + " Hin- und Rückfahrt ("
                + chosen["label"]
                + ")",
                "eur": fuel,
                "basis": chosen["basis"] + " (lokale Annahmen; keine Pkw-Vollkosten)",
            }
        )
    else:
        fuel = None
        unknown.append("Fahrt")
    if prefs.food_eur is not None:
        total += prefs.food_eur
        parts.append(
            {"name": "Optionale Verpflegung", "eur": prefs.food_eur, "basis": "Lokale Annahme für diese Familie"}
        )
    car = " E-Auto" if chosen and chosen["vehicle"] == "electric" else ""
    fuel_text = (" · Fahrt" + car + " ca. " + eur(fuel)) if fuel is not None else ""
    if not admission_known:
        label = "Eintritt unbekannt" + fuel_text
    elif admission == 0 and fuel is None:
        label = "Eintritt frei" + (" · Fahrt/Parken extra" if price.get("free") else " für euch · Fahrt extra")
    else:
        prefix = "Ab " if price.get("from_price") else "Ca. "
        label = prefix + eur(total) + " (Eintritt " + eur(admission) + (" + Fahrt" + car if fuel is not None else "") + ")"
        if "Parken" in unknown:
            label += " · Parken ?"
        if fuel is None:
            label += " · Fahrt extra"
    return {
        "label": label,
        "admission_eur": round(admission, 2) if admission_known else None,
        "known_subtotal_eur": round(total, 2),
        "parts": parts,
        "unknown": unknown,
        "note": "Keine Budgetgrenze. Kein Pkw-Wertverlust/Versicherung. Verpflegung nur bei lokaler Annahme.",
        "evidence_url": price.get("url", ""),
        "vehicle": chosen["vehicle"] if chosen else getattr(prefs, "vehicle", "combustion"),
        "trip_options": options,
        "price_date": price.get("verified_at", ""),
    }


def extract_price(text, url, verified_at=""):
    """Only explicit labelled prices. A generic 'ab X pro Person' never becomes adult/child tariffs."""
    import re
    from .contracts import Price

    amount = r"(\d{1,4}(?:[,.]\d{1,2})?)\s*(?:€|EUR)"
    adult = re.search(r"Erwachsene(?:r|n)?\s*:?\s*" + amount, text, re.I)
    child = re.search(r"Kinder\s+unter\s+(\d{1,2})\s*(?:Jahren?|J\.)?\s*:?\s*" + amount, text, re.I)
    free_child = re.search(r"Kinder\s+unter\s+(\d{1,2})\s*(?:Jahren?|J\.)?\s*:?\s*(?:frei|kostenlos)", text, re.I)
    free = bool(re.search(r"(?:^|\n)\s*Eintritt\s*:?\s*(?:frei|kostenlos)\s*(?:[.!]|$)", text, re.I | re.M))
    if not (adult or child or free_child or free):
        return Price()
    snippets = [m[0] for m in (adult, child, free_child) if m]
    if free:
        snippets.append("Eintritt frei")
    return Price(
        adult=float(adult[1].replace(",", ".")) if adult else None,
        child=float(child[2].replace(",", ".")) if child else None,
        child_under=int(child[1]) if child else None,
        child_free_under=int(free_child[1]) if free_child else None,
        free=free,
        evidence="; ".join(snippets)[:1000],
        url=url,
        verified_at=verified_at,
    )
