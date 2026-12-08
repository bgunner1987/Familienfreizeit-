"""Reproducible explanations. Uncertainty is shown and penalised, not silently hidden.

Hard exclusions only for real evidence (blocked by you, explicit age limit, verified
drive time above the limit, your exclusion words). Everything that is merely unclear
(toddler suitability, estimated drive time, multi-day opening hours) stays visible
with a visible hint and a score penalty.
"""

import re
import hashlib
from datetime import datetime
from .grouping import normalized, suitability
from .family_context import family_context
from .routing import eligible, safe_number
from .learning import affinity
from ff_probe.config import TZ

PENALTY = {
    "review": 8,
    "period": 3,
    "route_town": 2,
    "route_estimated": 4,
    "route_crossing": 8,
    "route_unknown": 12,
    "route_maybe_far": 10,
    "detail_stale": 5,
}


def terms(value):
    return {
        x
        for x in re.findall(r"[\wäöüß]+", value.casefold())
        if len(x) > 3
        and x not in {"gerne", "interesse", "interessieren", "möchten", "etwas", "sowie", "auch", "nicht", "keine"}
    }


def route_assessment(route, item, prefs):
    """Return (hard_exclusion or None, penalty, flag or None, reason)."""
    route = route or {"status": "unknown", "reason": "Lokaler Router noch nicht eingerichtet"}
    ok, reason = eligible(route, item, prefs)
    if ok:
        if route.get("approximate_destination"):
            return None, PENALTY["route_town"], "Fahrzeit bis Ortsmitte", reason + "; Ziel nur als Ortsmitte bekannt"
        return None, 0, None, reason
    status = route.get("status")
    if status in {"ok", "stale"} and route.get("ferry") is False:
        try:
            longest = max(
                safe_number(route["outbound_seconds"], 86400), safe_number(route["return_seconds"], 86400)
            )
        except Exception:
            longest = None
        if longest is not None:
            if longest > prefs.max_minutes * 60:
                return "Fahrzeit über " + str(prefs.max_minutes) + " Minuten (berechnet)", 0, None, reason
            return (
                None,
                PENALTY["route_estimated"],
                "Fahrzeit älterer Stand",
                f"Berechnete Fahrzeit ca. {round(longest / 60)} Min., Stand älter als 14 Tage",
            )
    if status == "estimated":
        try:
            longest = max(float(route["outbound_seconds"]), float(route["return_seconds"]))
        except (KeyError, TypeError, ValueError):
            longest = None
        if longest is not None and longest > (prefs.max_minutes + 10) * 60:
            return "Vermutlich zu weit (geschätzt über " + str(prefs.max_minutes) + " Min.)", 0, None, reason
        minutes = round(longest / 60) if longest else None
        if longest is not None and longest > prefs.max_minutes * 60:
            return (
                None,
                PENALTY["route_maybe_far"],
                "evtl. über " + str(prefs.max_minutes) + " Min.",
                f"Geschätzt ca. {minutes} Min.; könnte über der Grenze liegen",
            )
        if route.get("elbe_crossing"):
            return (
                None,
                PENALTY["route_crossing"],
                "Elbquerung",
                f"Geschätzt ca. {minutes} Min. inkl. Elbquerung (Fähre/Brücke) – Zeiten prüfen",
            )
        return None, PENALTY["route_estimated"], "Fahrzeit geschätzt", f"Fahrzeit grob geschätzt: ca. {minutes} Min."
    detail = route.get("reason")
    return (
        None,
        PENALTY["route_unknown"],
        "Fahrzeit unbekannt",
        "Fahrzeit unbekannt" + (": " + str(detail) if detail else ""),
    )


def evaluate(item, prefs, mode, when, feedback, profile=None):
    title = normalized(item["title"] + " " + item["location"])
    active = [o for o in item["occurrences"] if o.get("status", "scheduled") == "scheduled"]
    checks = [(o, suitability(item, prefs, datetime.fromisoformat(o["start"]).astimezone(TZ).date())) for o in active]
    with_child = [o["start"] for o, a in checks if a["with_child"]]
    eligible_checks = [a for o, a in checks if o["start"] in with_child]
    age = (
        eligible_checks[0]
        if mode == "with_child" and eligible_checks
        else checks[0][1]
        if checks
        else suitability(item, prefs, when)
    )
    excluded, flags, penalties, notes_soft = [], [], 0, []
    if feedback.get("blocked"):
        excluded.append("Von euch dauerhaft gesperrt")
    exclusions = [normalized(t) for t in re.split(r"[,;\n]", prefs.exclusions) if t.strip()]
    if any(t and t in title for t in exclusions):
        excluded.append("Entspricht einem hinterlegten Ausschluss")
    if mode == "with_child" and not with_child:
        excluded.append(age["reason"])
    if not active:
        excluded.append("Kein Termin an diesem Tag")
    if item.get("detail_stale"):
        penalties += PENALTY["detail_stale"]
        flags.append("Details prüfen")
        notes_soft.append("Detail-Neuprüfung fehlgeschlagen; vor dem Besuch beim Veranstalter bestätigen")
    if active and all(o.get("from_period") for o in active):
        penalties += PENALTY["period"]
        flags.append("Öffnungszeit prüfen")
        notes_soft.append("Mehrtägiges Angebot: Öffnungszeiten an diesem Tag beim Veranstalter prüfen")
    context = family_context(item, prefs, when, age)
    if mode == "with_child" and context["review_required"]:
        penalties += PENALTY["review"]
        flags.append("Kleinkind-Eignung unklar")
        notes_soft.append(context["reason"])
    interests = terms(prefs.interests + " " + " ".join(prefs.adult_interests))
    words = terms(item["title"] + " " + item.get("category", "") + " " + item.get("description", "")[:400])
    fit = 0.5 if not interests else min(1, 0.35 + len(interests & words) * 0.2)
    if feedback.get("interest") == 1:
        fit = min(1, fit + 0.15)
    elif feedback.get("interest") == -1:
        fit = max(0, fit - 0.3)
    kind = item.get("offering_type")
    # One-off events are what makes a weekend special; evergreen destinations fill gaps.
    rarity = {"event": 0.7, "occasional_series": 0.6, "regular_series": 0.3, "destination_candidate": 0.35}.get(
        kind, 0.5
    )
    last = feedback.get("visits", [])
    if last:
        v = last[0]
        days = (when - datetime.fromisoformat(v["visited_on"]).date()).days
        if kind == "destination_candidate":
            key = item.get("cooldown_key") or "other"
            cooldown = prefs.cooldown_days.get(key, prefs.cooldown_days.get("other", 60))
        else:
            cooldown = prefs.cooldown_days.get(item["category"], prefs.cooldown_days.get("event", 30))
        if v.get("soon"):
            cooldown = max(1, cooldown // 3)
        gap = max(0, min(1, days / max(1, cooldown)))
    else:
        gap = 0.65
    taste, taste_reason, _ = affinity(item, profile or [])
    history = 0.5 + 0.5 * taste
    scores = {"interests": fit, "rarity": rarity, "visit_gap": gap, "season_weather": 0.5, "history": history}
    total = sum(scores[k] * v for k, v in prefs.weights.items()) / sum(prefs.weights.values())
    route = item.get("route") or {"status": "unknown", "reason": "Lokaler Router noch nicht eingerichtet"}
    hard, route_penalty, route_flag, route_reason = route_assessment(route, item, prefs)
    if hard:
        excluded.append(hard)
    penalties += route_penalty
    if route_flag:
        flags.append(route_flag)
    route_ok, _ = eligible(route, item, prefs)
    notes = []
    if taste_reason:
        notes.append(taste_reason)
    if interests & words:
        notes.append("Passt zu euren Interessen: " + ", ".join(sorted(interests & words)))
    if kind == "destination_candidate" and item.get("description"):
        notes.append(item["description"].split(". ")[0].rstrip("."))
    elif mode == "with_child" and not context["review_required"] and context["priority"] >= 2:
        notes.append(context["reason"])
    if not notes:
        notes.append(item.get("series_note") or "Belegter Termin aus euren Quellen")
    if last:
        notes.append("Letzter Besuch senkt vorübergehend die Priorität, unabhängig von einer guten Bewertung")
    if mode == "flexible" and not age["with_child"]:
        notes.append("Nur ohne Kind sinnvoll; Begleitung muss vorab geklärt sein")
    uncertainty = notes_soft + [age["reason"], route_reason]
    bonus = context["priority"] if mode == "with_child" else 0
    selection = total * 100 + bonus - penalties
    return {
        "item_id": item["id"],
        "mode": mode,
        "score": round(total * 100, 2),
        "score_components": scores,
        "penalty": penalties,
        "taste": round(taste, 3),
        "excluded": excluded,
        "age": age,
        "route_eligible": route_ok,
        "route_reason": route_reason,
        "ready": not excluded,
        "verified": not excluded and route_ok and not flags,
        "flags": flags[:4],
        "why": ". ".join(notes[:2]) + ".",
        "uncertainty": uncertainty,
        "saved": bool(feedback.get("saved")),
        "unvisited": not bool(last),
        "family_context": context,
        "selection_priority": bonus,
        "selection_score": round(selection, 2),
        "review_required": mode == "with_child" and context["review_required"],
        "tie_breaker": hashlib.sha256((when.isoformat() + "|" + item["id"]).encode()).hexdigest(),
        "usable_starts": with_child if mode == "with_child" else [o["start"] for o in active],
    }


def venue_key(item):
    venue = normalized(item.get("location", ""))
    # A bare town name ("Lüneburg") is not a venue; keep different offers there apart.
    if len(venue.split()) <= 1:
        return venue + "|" + normalized(item.get("title", ""))[:40]
    return venue


def diverse(rows, items, count=10, *, max_destinations=4):
    if count <= 0:
        return []
    byid = {item["id"]: item for item in items}
    ordered = sorted(
        rows,
        key=lambda r: (
            -r.get("selection_score", r["score"]),
            r.get("tie_breaker", r["item_id"]),
        ),
    )
    selected, chosen = [], set()
    categories: dict[str, int] = {}
    venues = set()
    destinations = 0
    # First pass: at most two per category; second pass fills up to four per category and,
    # when events are scarce, lets a few more destinations fill the list.
    for limit, destination_cap in ((2, max_destinations), (4, max_destinations + 2)):
        for row in ordered:
            if row["item_id"] in chosen:
                continue
            item = byid[row["item_id"]]
            cat = item["category"]
            is_destination = item.get("offering_type") == "destination_candidate"
            # An event at a museum and the museum itself are different outings.
            venue = ("ziel:" if is_destination else "termin:") + venue_key(item)
            if categories.get(cat, 0) >= limit or venue in venues:
                continue
            if is_destination and destinations >= destination_cap:
                continue
            selected.append(row)
            chosen.add(row["item_id"])
            categories[cat] = categories.get(cat, 0) + 1
            venues.add(venue)
            destinations += is_destination
            if len(selected) == count:
                break
        if len(selected) == count:
            break
    selected.sort(key=lambda r: (-r.get("selection_score", r["score"]), r.get("tie_breaker", r["item_id"])))
    surprises = [r for r in selected if r.get("ready") and r.get("unvisited") and not r.get("flags")]
    if surprises:
        counts = {c: sum(byid[r["item_id"]]["category"] == c for r in ordered) for c in categories}
        choice = min(surprises, key=lambda r: (counts[byid[r["item_id"]]["category"]], -r["score"]))
        choice["surprise"] = True
    return selected


def detail_candidates(rows, items, count=12):
    """Detail pages are fetched for the best candidates, including unclear ones."""
    return diverse([r for r in rows if not r["excluded"]], items, count=count)


def rank_all(items, prefs, when, store, profile=None):
    result = {}
    for mode in ["with_child", "without_child", "flexible"]:
        rows = [evaluate(item, prefs, mode, when, store.feedback_for(item["id"]), profile) for item in items]
        ready = diverse([r for r in rows if r["ready"]], items)
        result[mode] = {
            "ready": ready,
            "preselection": [],
            "all": rows,
            "note": (
                "Unsichere Angaben (Fahrzeit geschätzt, Kleinkind-Eignung unklar, Öffnungszeit offen) bleiben "
                "sichtbar, rutschen aber nach hinten. Ausgeschlossen wird nur, was belegt nicht passt. "
                + (
                    "Keine Interessen hinterlegt: persönlicher Teilwert neutral. "
                    if not terms(prefs.interests + " ".join(prefs.adult_interests))
                    else "Interessen aus euren lokalen Angaben abgeglichen. "
                )
                + "Bewertungen wirken auch auf ähnliche Angebote (Kategorie, Ort, Veranstalter, Stichworte)."
            ),
            "review": [r for r in rows if r.get("review_required") and not r["excluded"]],
        }
    return result
