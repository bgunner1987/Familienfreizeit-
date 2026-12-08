"""Learn from your own feedback: ratings and reactions carry over to *similar* offers.

Every rated/visited/marked offer becomes a reference point with a signal between
-1 (did not like) and +1 (loved it). A new offer is compared with these reference
points by category, venue, organiser website and title words. The weighted result
is an affinity between -1 and +1 plus a short, human readable reason.
"""

import re
from urllib.parse import urlsplit

from .grouping import normalized

# Portals list many unrelated organisers; the same host says nothing about taste.
AGGREGATORS = {
    "www.lueneburg.info",
    "lueneburg.info",
    "www.entdecke-nds.de",
    "kinderflohmarkt.com",
    "www.marktcom.de",
    "meine-flohmarkt-termine.de",
    "www.khk-bleckede.de",
}
STOP = {
    "und", "oder", "der", "die", "das", "den", "dem", "des", "ein", "eine", "einer", "im", "in", "am", "an",
    "auf", "mit", "fur", "von", "vom", "zum", "zur", "bei", "aus", "nach", "uber", "unter", "ab", "bis",
    "the", "and", "for", "ihr", "wir", "sie", "es", "uhr", "tag", "tage", "jahr", "neu", "alle", "grosse",
    "grosser", "kleine", "kleiner", "lüneburg", "luneburg", "bleckede", "region", "veranstaltung",
}
GENERIC_CATEGORIES = {"event", "other"}


def title_terms(text):
    words = re.findall(r"[a-z0-9]+", normalized(text))
    return {w for w in words if len(w) > 3 and w not in STOP and not w.isdigit()}


def venue(location):
    text = normalized(location or "")
    text = re.sub(r"\b\d{5}\b", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def features(item):
    host = urlsplit(item.get("canonical_url") or item.get("url") or "").netloc.lower()
    return {
        "id": item.get("id"),
        "category": item.get("category") or "event",
        "venue": venue(item.get("location", "")),
        "host": "" if host in AGGREGATORS else host,
        "terms": title_terms(item.get("title", "")),
        "title": item.get("title", ""),
        "kind": item.get("offering_type", "event"),
    }


def similarity(a, b):
    if a["id"] and a["id"] == b["id"]:
        return 1.0
    score = 0.0
    if a["category"] == b["category"]:
        score += 0.15 if a["category"] in GENERIC_CATEGORIES else 0.35
    if a["venue"] and b["venue"]:
        if a["venue"] == b["venue"]:
            score += 0.3
        else:
            va, vb = set(a["venue"].split()), set(b["venue"].split())
            shared = {w for w in va & vb if len(w) > 3 and w not in STOP}
            if shared and len(shared) / max(1, min(len(va), len(vb))) >= 0.5:
                score += 0.15
    if a["host"] and a["host"] == b["host"]:
        score += 0.1
    if a["terms"] and b["terms"]:
        overlap = len(a["terms"] & b["terms"]) / len(a["terms"] | b["terms"])
        score += 0.4 * min(1.0, overlap * 2)
    return min(1.0, score)


def signal(feedback):
    """Translate stored feedback of one offer into a taste signal in [-1, 1]."""
    stars = [v["stars"] for v in feedback.get("visits", []) if v.get("stars")]
    parts = []  # (direction in [-1,1], weight)
    if stars:
        parts.append(((sum(stars) / len(stars) - 3) / 2, 1.0))
    if feedback.get("interest") == 1:
        parts.append((1.0, 0.5))
    elif feedback.get("interest") == -1:
        parts.append((-1.0, 0.6))
    if feedback.get("blocked"):
        parts.append((-1.0, 1.0))
    if feedback.get("hidden") == 1:
        parts.append((-1.0, 0.3))
    if feedback.get("saved"):
        parts.append((1.0, 0.3))
    if feedback.get("soon") == 1:
        parts.append((1.0, 0.4))
    weight = sum(w for _, w in parts)
    if not weight:
        return None
    mean = sum(v * w for v, w in parts) / weight
    # Weak signals (only "gemerkt") count less than a real rating.
    return max(-1.0, min(1.0, mean * min(1.0, weight)))


def label_for(feedback, value):
    stars = [v["stars"] for v in feedback.get("visits", []) if v.get("stars")]
    if stars:
        return f"{round(sum(stars) / len(stars), 1):g}★".replace(".", ",")
    if feedback.get("blocked"):
        return "gesperrt"
    if feedback.get("interest") == -1:
        return "„eher nicht“"
    if feedback.get("interest") == 1:
        return "„interessiert mich“"
    if feedback.get("saved"):
        return "gemerkt"
    return "positiv" if value > 0 else "negativ"


def build_profile(entries):
    """entries: iterable of (item, feedback). Returns list of reference points."""
    profile = []
    for item, feedback in entries:
        value = signal(feedback)
        if value is None or abs(value) < 0.05:
            continue
        profile.append({"features": features(item), "signal": value, "label": label_for(feedback, value)})
    return profile


def affinity(item, profile, *, min_similarity=0.3):
    """Return (affinity in [-1,1], reason text or '', strongest match title)."""
    if not profile:
        return 0.0, "", None
    f = features(item)
    total, weights, best = 0.0, 0.0, None
    for ref in profile:
        sim = similarity(f, ref["features"])
        if sim < min_similarity:
            continue
        # Exact same offer counts fully; similar ones by similarity.
        total += sim * ref["signal"]
        weights += sim
        contribution = sim * ref["signal"]
        if best is None or abs(contribution) > abs(best[0]):
            best = (contribution, ref, sim)
    if not weights:
        return 0.0, "", None
    # Damping: one weak match should not dominate the ranking.
    value = max(-1.0, min(1.0, total / (weights + 0.6)))
    _, ref, sim = best
    title = ref["features"]["title"]
    same = ref["features"]["id"] == f["id"]
    if same:
        reason = ("Euer eigenes Feedback dazu: " + ref["label"]) if abs(value) >= 0.05 else ""
    elif value >= 0.05:
        reason = f"Ähnlich wie „{title}“ ({ref['label']})"
    elif value <= -0.05:
        reason = f"Ähnelt „{title}“ ({ref['label']}) – deshalb weiter hinten"
    else:
        reason = ""
    return value, reason, title


def summary(profile, limit=4):
    """What the system has learned so far, for the dashboard."""
    likes, dislikes = {}, {}
    names = {
        "market": "Märkte & Flohmärkte",
        "seasonal_market": "Weihnachts-/Saisonmärkte",
        "exhibition": "Museen & Ausstellungen",
        "nature": "Natur & Tiere",
        "culture": "Konzerte, Theater & Lesungen",
        "workshop": "Kurse & Mitmachen",
        "event": "Feste & Veranstaltungen",
        "animals": "Tiere",
        "swimming": "Baden",
        "play": "Spielen & Toben",
    }
    for ref in profile:
        cat = names.get(ref["features"]["category"], ref["features"]["category"])
        bucket = likes if ref["signal"] > 0 else dislikes
        bucket[cat] = bucket.get(cat, 0) + abs(ref["signal"])
    top = lambda d: [k for k, _ in sorted(d.items(), key=lambda kv: -kv[1])][:limit]  # noqa: E731
    return {"likes": top(likes), "dislikes": top(dislikes), "references": len(profile)}
