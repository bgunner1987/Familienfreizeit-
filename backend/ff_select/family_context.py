"""Program clues are selection heuristics, never an invented participation age."""

import re

from .grouping import normalized


def program_hints(text):
    value = normalized(text)[:6000]
    baby = bool(
        re.search(
            r"\b(?:baby(?:kurs|schwimmen|treff|massage)|krabbelgruppe|kleinkindgruppe)\b|"
            r"\b(?:kurs|workshop|musik|spielen|treff|gruppe|programm|angebot)\s+(?:\w+\s+){0,3}f(?:u|ue)r\s+(?:babys?|sauglinge?|kleinkinder)\b|"
            r"\bbabys?\s+(?:sind\s+)?willkommen\b",
            value,
        )
    )
    # Do not turn an explicit negative statement into a positive program clue.
    if re.search(r"\b(?:nicht|keine?|ohne|ungeeignet)\b.{0,40}\b(?:babys?|sauglinge?|kleinkind\w*)\b", value):
        baby = False
    family = bool(
        re.search(r"\bfamilien(?:ausstellung|fest|programm|tag|nachmittag|fuhrung|konzert)\b|\bganze familie\b", value)
        # 0.5.0: common child-oriented formats; explicit age limits are still checked separately.
        or re.search(
            r"\b(?:kinder\w*|familie\w*|laterne\w*|marchen\w*|puppen(?:theater|buhne|spiel)\w*|kasper\w*|"
            r"nikolaus\w*|bilderbuch\w*|krabbel\w*|streichel\w*|spielplatz\w*|mitmach\w*)\b",
            value,
        )
    )
    participation = bool(
        re.search(r"\b\w*kurse?\b|\bworkshops?\b|\bmalwerkstatt\b|\byoga\b|\bqi gong\b|\bmeditation\b", value)
    )
    return {"baby_program": baby, "family_program": family, "participation_program": participation}


def family_context(item, prefs, when, age):
    from .models import completed_years

    hints = item.get("program_hints") or program_hints(item["title"])
    toddler = completed_years(prefs.child_birth, when) < 3
    open_format = item.get("category") in {"market", "seasonal_market", "exhibition", "nature"}
    review = bool(
        toddler
        and age["status"] == "unknown"
        and not hints["baby_program"]
        and not open_format
        and (hints["participation_program"] or not hints["family_program"])
    )
    if review:
        priority = 0
        reason = (
            "Kurs/Workshop: Kleinkindteilnahme oder passive Begleitung nicht belegt; erst manuell klären"
            if hints["participation_program"]
            else "Programm/Begleitung mit Kleinkind nicht geklärt; erst manuell prüfen, keine Altersunverträglichkeit behauptet"
        )
    elif age["status"] == "compatible":
        priority = 5
        reason = "Belegte Altersgruppe am Veranstaltungstag erfüllt; Komfort/Begleitung weiter prüfen"
    elif hints["baby_program"]:
        priority = 4
        reason = "Quellentitel/-beschreibung nennt Babys/Kleinkinder; genaue Eignung und Begleitung bleiben zu prüfen"
    elif hints["family_program"]:
        priority = 3
        reason = "Quellentitel/-beschreibung nennt Familienprogramm; keine pauschale Kleinkindfreigabe"
    elif item.get("category") in {"market", "seasonal_market"}:
        priority = 2
        reason = "Markt/Basar als vorläufige Ausflugsform; Kleinkindkomfort nicht bestätigt"
    elif item.get("category") in {"exhibition", "nature"}:
        priority = 1
        reason = "Ausstellungs-/Naturangebot als vorläufiger Prüfkandidat; Begleitung/Komfort offen"
    else:
        priority = 0
        reason = "Keine besonderen Familienhinweise belegt; Begleitung und Komfort offen"
    return {"priority": priority, "review_required": review, "reason": reason, "hints": hints}
