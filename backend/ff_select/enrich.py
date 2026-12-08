"""Small bounded detail lookups. Coordinates come from the matched source event."""

import asyncio
import json
from datetime import datetime, UTC, timedelta
from difflib import SequenceMatcher
from typing import Any

from ff_core.parsers import parse, clean, walk_json
from ff_core.security import SourceError
from ff_probe.markets import public_market_events
from lxml import html

from .grouping import normalized, age_evidence, category
from .family_context import program_hints


def extract_detail(body, mime, url, title) -> dict[str, Any]:
    parsed = parse(body, mime, url)
    parsed.events.extend(public_market_events(body, mime, url))
    wanted = normalized(title)
    matches = [e for e in parsed.events if SequenceMatcher(None, wanted, normalized(e.title)).ratio() >= 0.9]
    if not matches:
        return {
            "status": "no_matched_event",
            "reason": "Detailseite enthält keinen sicher zuordenbaren strukturierten Termin",
            "url": url,
        }
    sample = matches[0]
    proof = age_evidence(title + ". " + sample.description)
    if "html" in mime:
        tree = html.fromstring(body)
        for block in tree.xpath('//script[@type="application/ld+json"]/text()')[:30]:
            try:
                nodes = walk_json(json.loads(block))
                for node in nodes:
                    if SequenceMatcher(None, wanted, normalized(node.get("name", ""))).ratio() < 0.9:
                        continue
                    raw = node.get("typicalAgeRange")
                    if isinstance(raw, str):
                        import re

                        m = re.fullmatch(r"(\d{1,2})-(\d{1,2})?", raw.strip())
                        if m:
                            structured = {"min_age": int(m[1]), "max_age": int(m[2]) if m[2] else None}
                            if proof["min_age"] is not None and proof["min_age"] != structured["min_age"]:
                                proof["conflict"] = True
                            proof.update(**structured, evidence="typicalAgeRange: " + raw)
            except (ValueError, TypeError, RecursionError):
                continue
    coord = None
    coords = {(e.lat, e.lon) for e in matches if e.lat is not None and e.lon is not None}
    if len(coords) == 1:
        lat, lon = next(iter(coords))
        coord = {"lat": lat, "lon": lon, "quality": "source_venue", "url": url}
    elif len(coords) > 1:
        coord = {"quality": "ambiguous", "url": url}
    return {
        "status": "matched",
        "url": url,
        "coordinate": coord,
        "age": proof,
        "description_excerpt": clean(sample.description)[:1200],
        "evidence": sample.evidence[:500],
        "price": sample.price.model_dump(mode="json"),
        "occurrences": [{"start": e.start.isoformat(), "status": e.status} for e in matches[:120]],
        "method": sample.method,
    }


async def enrich(items, fetcher, store, *, limit=12, emit=print, force=False):
    used = 0
    diagnostics = []
    for item in items:
        cached = store.cached("details", item["canonical_url"])
        data = None
        cached_fresh = False
        if cached:
            try:
                cached_fresh = datetime.now(UTC) - datetime.fromisoformat(cached["checked_at"]) < timedelta(days=3)
            except (ValueError, TypeError):
                pass
        if cached_fresh and not force:
            data = dict(cached["data"], checked_at=cached["checked_at"], cache=True)
        elif used < limit:
            used += 1
            emit(f"  Detail {used}/{limit}: {item['title']}", flush=True)
            try:
                fetched = await fetcher.fetch(item["url"])
                data = await asyncio.to_thread(extract_detail, fetched.body, fetched.mime, fetched.url, item["title"])
                checked = fetched.fetched_at or datetime.now(UTC).isoformat()
                data.update(checked_at=checked, body_sha256=fetched.sha256)
                store.cache("details", item["canonical_url"], data, checked)
            except (SourceError, ValueError, OSError, TimeoutError) as exc:
                code = exc.code if isinstance(exc, SourceError) else type(exc).__name__
                diagnostics.append({"item_id": item["id"], "state": "failed", "code": code})
                if cached:
                    data = dict(cached["data"], checked_at=cached["checked_at"], cache=True, stale=True)
                else:
                    item["warnings"].append("Detailprüfung fehlgeschlagen: " + code)
        if data:
            item["detail_status"] = data["status"]
            item["detail_checked_at"] = data.get("checked_at")
            item["detail_stale"] = data.get("stale", False)
            if data.get("age"):
                item["age"] = data["age"]
            if data.get("status") == "matched":
                item["program_hints"] = program_hints(item["title"] + " " + data.get("description_excerpt", ""))
                item["category"] = category(item["title"], item["location"], data.get("description_excerpt", ""))
                if item["category"] == "exhibition" and item["offering_type"] == "regular_series":
                    item["offering_type"] = "destination_candidate"
                    item["series_note"] = (
                        "Wiederkehrendes Ausstellungsangebot; konkrete Tagesöffnung weiterhin separat prüfen"
                    )
            if data.get("coordinate"):
                item["coordinate"] = dict(data["coordinate"], checked_at=data.get("checked_at"))
            if data.get("price"):
                item["price"] = data["price"]
            if data.get("stale"):
                item["warnings"].append("Detailstand aus Cache; heutige Neuprüfung fehlgeschlagen")
            # Cancellation only applies to exactly the matched day's explicit occurrence.
            statuses = {e["start"]: e["status"] for e in data.get("occurrences", [])}
            for instance in item["occurrences"]:
                if statuses.get(instance["start"]) in {"cancelled", "postponed"}:
                    instance["status"] = statuses[instance["start"]]
        if "age" not in item:
            item["age"] = age_evidence(item["title"])
    return {"requests": used, "limit": limit, "diagnostics": diagnostics}
