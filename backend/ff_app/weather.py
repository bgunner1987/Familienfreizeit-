"""Small explainable optional adjustment, never inferred venue facts or weather."""

from datetime import datetime, timedelta
from ff_probe.config import TZ


def adjust(row, item, prefs, now):
    row["uncertainty"] = [x for x in row["uncertainty"] if x != "Wetter nicht berücksichtigt"]
    score, note = 0.5, "Wetter nicht berücksichtigt; fehlende Prognose oder unbelegter Indoor-/Outdoor-Status"
    indoor = item.get("indoor")
    if prefs.indoor_preference != "any" and indoor is not None:
        score = 0.7 if indoor == (prefs.indoor_preference == "indoor") else 0.3
    fresh = (
        prefs.weather_updated
        and prefs.weather_updated.tzinfo
        and timedelta(0) <= now - prefs.weather_updated <= timedelta(hours=36)
    )
    forecasts = {}
    if fresh:
        for value in prefs.weather:
            try:
                day = datetime.fromisoformat(value["datetime"]).astimezone(TZ).date()
                forecasts[day] = value.get("condition")
            except (KeyError, ValueError, TypeError):
                continue
    usable = row.get("usable_starts", [])
    conditions = [forecasts.get(datetime.fromisoformat(s).astimezone(TZ).date()) for s in usable]
    adverse = {"pouring", "rainy", "lightning", "lightning-rainy", "snowy", "snowy-rainy", "windy"}
    if indoor is not None and conditions and any(c in adverse for c in conditions):
        score = 0.8 if indoor else 0.15
        note = (
            "HA-Tagesprognose meldet Niederschlag/Wind; belegtes Indoor-Angebot bevorzugt"
            if indoor
            else "Belegtes Outdoor-Angebot bei Niederschlag/Wind niedriger priorisiert; vor Abfahrt prüfen"
        )
    elif indoor is not None and conditions and all(c for c in conditions):
        note = "HA-Tagesprognose berücksichtigt; keine örtliche Wettergarantie"
    if prefs.nap_start and prefs.nap_end:
        row["uncertainty"].append(
            "Schlaffenster " + prefs.nap_start + "–" + prefs.nap_end + "; Zeiten und Begleitung selbst abgleichen"
        )
    row["score_components"]["season_weather"] = score
    row["selection_score"] += (score - 0.5) * 100 * prefs.weights["weather"]
    row["uncertainty"].append(note)
