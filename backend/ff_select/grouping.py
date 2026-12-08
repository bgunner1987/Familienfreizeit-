"""Conservative offer grouping. A date range never implies daily opening."""

import hashlib
import re
import statistics
import unicodedata
from typing import Any
from datetime import datetime, timedelta
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode

from ff_probe.config import TZ


def normalized(value):
    text = unicodedata.normalize("NFKD", str(value)).casefold()
    return re.sub(r"\W+", " ", "".join(c for c in text if not unicodedata.combining(c))).strip()


def canonical(url):
    p = urlsplit(url)
    keep = [(k, v) for k, v in parse_qsl(p.query) if not k.startswith("utm_") and k not in {"fbclid", "gclid"}]
    return urlunsplit((p.scheme, p.netloc.lower(), p.path.rstrip("/") or "/", urlencode(keep), ""))


def category(title, location="", description=""):
    t = normalized(title)
    if re.search(r"^(?:vortrag|seminar|diskussion|workshop)\b", t):
        return "workshop"
    if re.search(
        r"flohmarkt|kinderbasar|second.?hand|trodel|tauschborse|basar|medien.?flohmarkt|\bhobbymarkt\b|\bwochenmarkt\b|\bbauernmarkt\b|\bkreativmarkt\b|\bvital markt\b",
        t,
    ):
        return "market"
    if re.search(r"weihnachtsmarkt|wintermarkt|adventsmarkt|kunsthandwerk", t):
        return "seasonal_market"
    if re.search(r"museum|ausstellung|biosphaerium|biber.*elbfische|filzwelt", t):
        return "exhibition"
    if re.search(r"natur|wald|tierpark|wander|lehrpfad", t):
        return "nature"
    if re.search(r"konzert|musik|theater|lesung|oper|literatur|\bjazz\b|\bfolk\b|\bband\b|\bcomedy\b|\bkabarett\b", t):
        return "culture"
    if re.search(r"kurs|workshop|malwerkstatt|bastel", t):
        return "workshop"
    if re.search(r"\bmuseum\b|kunstmuseum|kunsthalle|galerie", normalized(location)):
        return "exhibition"
    d = normalized(description)
    if re.search(r"\bausstellung\b|\bkunstausstellung\b", d):
        return "exhibition"
    if re.search(r"\bwochenmarkt\b|\bhobbymarkt\b|\bflohmarkt\b", d):
        return "market"
    return "event"


def group_offers(events, weekend):
    groups = {}
    end = weekend + timedelta(days=1)
    for raw in events:
        if raw.get("synthetic") or raw.get("status") != "scheduled":
            continue
        try:
            start = datetime.fromisoformat(raw["start"]).astimezone(TZ)
            finish = datetime.fromisoformat(raw.get("end") or raw["start"]).astimezone(TZ)
            url = canonical(raw["url"])
        except (KeyError, ValueError, TypeError):
            continue
        # Stable URL AND title: distinct performances sharing one calendar page stay separate.
        key = url + "|" + normalized(raw["title"])
        if key not in groups:
            ident = hashlib.sha256(key.encode()).hexdigest()[:24]
            groups[key] = {
                "id": ident,
                "title": raw["title"],
                "url": raw["url"],
                "canonical_url": url,
                "location": raw["location"],
                "source_ids": [],
                "occurrences": [],
                "periods": [],
                "all_dates": [],
                "checked_at": raw.get("checked_at"),
                "category": category(raw["title"], raw["location"]),
                "coordinate": None,
                "detail_status": "not_checked",
                "warnings": [],
            }
        item = groups[key]
        item["source_ids"] = sorted(set(item["source_ids"] + raw.get("source_ids", [])))
        item["all_dates"].append(start.date().isoformat())
        kind = raw.get("date_kind", "period" if finish - start >= timedelta(hours=24) else "single_day")
        if kind == "period":
            if start.date() <= end and finish.date() >= weekend:
                item["periods"].append(
                    {"start": raw["start"], "end": raw.get("end"), "evidence": raw.get("evidence", "")[:500]}
                )
                # Show multi-day offers (Weihnachtsmarkt, Ausstellung) on each weekend day
                # inside the period, clearly flagged: opening hours on that day are unconfirmed.
                for offset in range(2):
                    day = weekend + timedelta(days=offset)
                    if start.date() <= day <= finish.date():
                        stamp = datetime.combine(day, datetime.min.time(), TZ).isoformat()
                        if not any(e["start"][:10] == day.isoformat() for e in item["occurrences"]):
                            item["occurrences"].append(
                                {
                                    "start": stamp,
                                    "end": None,
                                    "time_confirmed": False,
                                    "end_time_confirmed": False,
                                    "all_day": True,
                                    "method": raw.get("method"),
                                    "evidence": raw.get("evidence", "")[:500],
                                    "from_period": True,
                                    "period_start": raw["start"],
                                    "period_end": raw.get("end"),
                                }
                            )
        elif weekend <= start.date() <= end:
            instance = {
                k: raw.get(k)
                for k in ["start", "end", "time_confirmed", "end_time_confirmed", "all_day", "method", "evidence"]
            }
            if not any(e["start"] == instance["start"] for e in item["occurrences"]):
                day_text = start.date().isoformat()
                item["occurrences"] = [
                    e for e in item["occurrences"] if not (e.get("from_period") and e["start"][:10] == day_text)
                ]
                item["occurrences"].append(instance)
        if len(raw.get("location", "")) > len(item["location"]):
            item["location"] = raw["location"]
        if raw.get("lat") is not None and raw.get("lon") is not None:
            item["coordinate"] = {
                "lat": raw["lat"],
                "lon": raw["lon"],
                "quality": "source_venue",
                "url": raw["url"],
                "checked_at": raw.get("checked_at"),
            }
    items = []
    for item in groups.values():
        if not item["occurrences"] and not item["periods"]:
            continue
        days = sorted({datetime.fromisoformat(d).date() for d in item.pop("all_dates")})
        gaps = [(b - a).days for a, b in zip(days, days[1:])]
        recurring = len(days) >= 3 and gaps and statistics.median(gaps) <= 14
        if recurring and item["category"] == "exhibition":
            kind, note = (
                "destination_candidate",
                "Wiederkehrendes Ausstellungs-/Ausflugsangebot; Dauerziel-Einstufung aus beobachteten Terminen, Öffnungszeiten separat prüfen",
            )
        elif recurring:
            kind, note = (
                "regular_series",
                "Mehrere nahe beieinanderliegende Termine beobachtet; Seriencharakter vermutet",
            )
        elif len(days) >= 3 and gaps and statistics.median(gaps) >= 20:
            kind, note = "occasional_series", "Seltenere Terminserie beobachtet; kein pauschaler Ausschluss"
        else:
            kind, note = (
                "event",
                "Einzelner/bislang selten beobachteter Termin; keine vollständige Serienhistorie bekannt",
            )
        item.update(
            offering_type=kind,
            series_note=note,
            observed_days=len(days),
            date_kind=(
                "period_days"
                if item["occurrences"] and all(o.get("from_period") for o in item["occurrences"])
                else "concrete"
                if item["occurrences"]
                else "period_only"
            ),
        )
        item["occurrences"].sort(key=lambda x: x["start"])
        items.append(item)
    return sorted(items, key=lambda x: (x["occurrences"][0]["start"] if x["occurrences"] else "9999", x["title"]))


def age_evidence(text):
    # Admission prices/free-under rules are not participation age limits.
    value = " ".join(str(text).split())[:5000]
    result: dict[str, Any] = {"min_age": None, "max_age": None, "adult_only": False, "evidence": ""}
    if re.search(r"\b(nur für Erwachsene|ab 18 Jahren|ab 18 Jahre|FSK\s*18)\b", value, re.I):
        result.update(
            min_age=18,
            adult_only=True,
            evidence=value[:250],
        )
    else:
        for pattern in [
            r"\b(?:für )?Kinder\s+(?:im Alter )?von\s+(\d{1,2})\s+bis\s+(\d{1,2})\s+Jahren?",
            r"\bab\s+(\d{1,2})\s*(?:Jahr(?:en?)?|J\.)\b",
        ]:
            m = re.search(pattern, value, re.I)
            if m and not re.search(
                r"eintritt|kostenlos|gratis|frei", value[max(0, m.start() - 45) : m.start()].lower()
            ):
                result.update(min_age=int(m[1]), max_age=int(m[2]) if m.lastindex == 2 else None, evidence=m[0])
                break
    return result


def suitability(item, prefs, when):
    from .models import completed_years

    proof = item.get("age", age_evidence(item["title"]))
    age = completed_years(prefs.child_birth, when)
    inappropriate = (
        (proof.get("min_age") is not None and age < proof["min_age"])
        or (proof.get("max_age") is not None and age > proof["max_age"])
        or proof.get("adult_only")
    )
    if proof.get("conflict"):
        return {
            "status": "needs_check",
            "with_child": False,
            "without_child": True,
            "reason": "Widersprüchliche Altersangaben; manuell prüfen",
            "evidence": proof.get("evidence", ""),
        }
    return {
        "status": "incompatible" if inappropriate else "compatible" if proof.get("min_age") is not None else "unknown",
        "with_child": not bool(inappropriate),
        "without_child": True,
        "reason": (
            "Kind am Termin zu jung/außerhalb der belegten Altersgruppe"
            if inappropriate
            else "Altersgrenze erfüllt"
            if proof.get("min_age") is not None
            else "Keine belegte Altersgrenze; Eignung/Komfort nicht bestätigt"
        ),
        "evidence": proof.get("evidence", ""),
    }
