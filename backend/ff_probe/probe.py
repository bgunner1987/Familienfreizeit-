"""Direct public fetch -> original source parser -> isolated facts and diagnostics."""

import asyncio
import hashlib
import platform
import re
import shutil
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit

from ff_core.parsers import parse
from ff_core.security import PublicFetcher, SourceError

from .calendars import PAGE_SIZE, calendar_request, candidate_hints, event_date_kind, is_lue_calendar, khk_rss, lue_page
from .config import TZ
from .markets import public_market_events, normalize_market_precision


def iso_now():
    return datetime.now(UTC).isoformat()


def normal(value):
    return re.sub(r"\W+", " ", value.casefold()).strip()


def local_start(value):
    return datetime.fromisoformat(value).astimezone(TZ)


def weekend_after(today):
    return today + timedelta(days=(5 - today.weekday()) % 7)


def classify_dates(events, now, days, weekend=None):
    today = now.astimezone(TZ).date()
    last = today + timedelta(days=days)
    weekend = weekend or weekend_after(today)
    counts = {
        "total": len(events),
        "in_window": 0,
        "next_weekend": 0,
        "next_weekend_periods": 0,
        "weekend_offers": 0,
        "distinct_offers": 0,
        "past": 0,
        "later_than_window": 0,
        "cancelled_or_postponed": 0,
    }
    offers, weekend_offers = set(), set()
    for event in events:
        start = local_start(event["start"])
        end = local_start(event.get("end") or event["start"])
        if event.get("status") != "scheduled":
            counts["cancelled_or_postponed"] += 1
            continue
        if end.date() < today:
            counts["past"] += 1
            continue
        if start.date() > last:
            counts["later_than_window"] += 1
            continue
        counts["in_window"] += 1
        offer = (event["url"], normal(event["title"]))
        offers.add(offer)
        if start.date() <= weekend + timedelta(days=1) and end.date() >= weekend:
            kind = event.get("date_kind", "period" if end - start >= timedelta(hours=24) else "single_day")
            if kind == "period":
                counts["next_weekend_periods"] += 1
            else:
                counts["next_weekend"] += 1
                weekend_offers.add(offer)
    counts["distinct_offers"] = len(offers)
    counts["weekend_offers"] = len(weekend_offers)
    return counts


def preflight(root):
    # No Docker, systemd, SSH, HA, service tokens or model calls. Only local resource facts.
    try:
        memory = {
            line.split(":")[0]: int(line.split()[1])
            for line in Path("/proc/meminfo").read_text().splitlines()
            if len(line.split()) >= 2 and line.split()[1].isdigit()
        }
    except OSError:
        memory = {}
    available = memory.get("MemAvailable", 0) // 1024
    free = shutil.disk_usage(root).free // 1024**2
    return {
        "python": platform.python_version(),
        "architecture": platform.machine(),
        "available_ram_mib": available or None,
        "free_space_mib": free,
        "timezone": "Europe/Berlin",
        "scope": "Nur separater Pi-Testordner; kein Dienstzugriff und keine KI-Modellladung",
        "jetson_contacted": False,
        "ha_contacted": False,
        "docker_changed": False,
        "system_timers_changed": False,
    }


def html_hints(body, mime, base):
    return candidate_hints(body, mime, base)


def record_event(event, source_id, page, checked_at):
    # No descriptions/photos/phones, no household fields, no inferred price/drive-time claims.
    return {
        "id": hashlib.sha256(
            (event.url + "|" + event.start.isoformat() + "|" + normal(event.title)).encode()
        ).hexdigest()[:24],
        "title": event.title,
        "start": event.start.isoformat(),
        "end": event.end.isoformat() if event.end else None,
        "all_day": event.all_day,
        "location": event.location,
        "url": event.url,
        "status": event.status,
        "method": event.method,
        "confidence": event.confidence,
        "evidence": event.evidence[:500],
        "source_ids": [source_id],
        "fetched_pages": [page],
        "checked_at": checked_at,
        "synthetic": event.synthetic,
        "date_kind": event_date_kind(event),
        "time_confirmed": not event.all_day,
        "end_time_confirmed": bool(event.end and not event.all_day and event.method != "html-public-calendar-list"),
        "methods": [event.method],
        "verification": "calendar_listing" if event.method == "html-public-calendar-list" else "source_detail_or_feed",
        "note": "Quellenkandidat; Eignung, Aktualität, Preis und tatsächliche Pkw-Anfahrt nicht abgenommen",
    }


def merge_event(records, event):
    identity = (event["url"], event["start"], normal(event["title"]))
    for old in records:
        same = identity == (old["url"], old["start"], normal(old["title"])) or (
            old["start"] == event["start"]
            and normal(old["title"]) == normal(event["title"])
            and normal(old["location"]) == normal(event["location"])
        )
        if same:
            old["source_ids"] = sorted(set(old["source_ids"] + event["source_ids"]))
            old["fetched_pages"] = sorted(set(old["fetched_pages"] + event["fetched_pages"]))
            old["methods"] = sorted(set(old.get("methods", [old["method"]]) + event.get("methods", [event["method"]])))
            if event["confidence"] > old["confidence"] or len(event["location"]) > len(old["location"]):
                old.update({k: event[k] for k in ["location", "method", "confidence", "evidence"]})
            if event.get("verification") == "source_detail_or_feed":
                old["verification"] = event["verification"]
            if event.get("end_time_confirmed"):
                old["end"] = event["end"]
                old["end_time_confirmed"] = True
            return
    records.append(event)


class Probe:
    def __init__(self, settings, fetcher=None, emit=print, now=None, weekend=None):
        self.settings = settings
        # The caller's target weekend (Saturday). On a Sunday this is *yesterday*,
        # so a manual re-check on Sunday still reads the running weekend.
        self.target_weekend = weekend
        self.fetcher = fetcher or PublicFetcher(settings)
        self.emit = emit
        self.now = now or datetime.now(TZ)
        self.records = []
        self.results = []
        self.pages_used = 0
        self.started = iso_now()
        self.monotonic_start = time.monotonic()

    async def _source(self, source, result):
        queue = [(source["url"], 0, "root")]
        seen: set[str] = set()
        notes: list[str] = []
        weekend = self.target_weekend or weekend_after(self.now.astimezone(TZ).date())
        root_host = urlsplit(source["url"]).netloc
        # url -> (first day, last day, label); Saturday and Sunday are read separately so a
        # long Saturday programme cannot push all Sunday entries beyond the page limit.
        calendar_ranges: dict[str, tuple] = {}
        range_pages: dict[str, int] = {}
        fallback_queued = False
        allowed_calendars = set(source.get("calendar_urls", []))
        calendar_pages = 0
        detail_urls: list[str] = []
        calendar_hashes: set[str] = set()
        while queue and len(seen) < self.settings.max_pages and self.pages_used < self.settings.max_total_pages:
            url, depth, role = queue.pop(0)
            if url in seen:
                continue
            if urlsplit(url).netloc != root_host and url not in allowed_calendars:
                continue
            seen.add(url)
            self.pages_used += 1
            page = {"url": url, "depth": depth, "role": role, "http_status": None, "state": "started"}
            result["pages"].append(page)
            self.emit(
                "    Abruf " + str(len(seen)) + "/" + str(self.settings.max_pages) + ": " + url,
                flush=True,
            )
            try:
                fetched = await self.fetcher.fetch(url)
                checked = fetched.fetched_at or iso_now()
                page.update(
                    {
                        "http_status": fetched.status,
                        "final_url": fetched.url,
                        "mime": fetched.mime,
                        "bytes": len(fetched.body),
                        "sha256": fetched.sha256,
                        "checked_at": checked,
                    }
                )
                hints = html_hints(fetched.body, fetched.mime, fetched.url)
                page["hints"] = hints
                if hints["bot_challenge"]:
                    raise SourceError(
                        "bot_challenge",
                        "HTML-Bot-/Browserprüfung erkannt; keine Umgehung",
                    )
                if hints["provider_error"]:
                    raise SourceError("provider_error", "Anbieter liefert eine Fehlerseite trotz HTTP 200")
                # Original source parser in a thread; PDF uses its own bounded child process.
                parsed = await asyncio.to_thread(
                    parse,
                    fetched.body,
                    fetched.mime,
                    fetched.url,
                    window_start=self.now - timedelta(days=7),
                    window_end=self.now + timedelta(days=self.settings.days),
                )
                extras = public_market_events(fetched.body, fetched.mime, fetched.url)
                if extras:
                    parsed.events.extend(extras)
                    parsed.status = "supported"
                normalize_market_precision(parsed.events, fetched.url)
                calendar = None
                if role == "weekend_calendar":
                    first, last, label = calendar_ranges.get(url, (weekend, weekend + timedelta(days=1), "both"))
                    try:
                        calendar = lue_page(fetched.body, fetched.url, first, last)
                    except ValueError as exc:
                        raise SourceError("calendar_filter_error", str(exc)) from exc
                    if calendar is None:
                        raise SourceError("calendar_layout_changed", "Erwartete öffentliche Kalenderstruktur fehlt")
                    requested_offset = re.search(r"/offset:(\d+)/", urlsplit(url).path)
                    expected_offset = int(requested_offset[1]) if requested_offset else 0
                    if calendar["offset"] != expected_offset:
                        raise SourceError(
                            "pagination_offset_ignored", "Anbieter hat den angefragten Seitenversatz nicht bestätigt"
                        )
                    if calendar["total"] and not calendar["rows"]:
                        raise SourceError(
                            "calendar_layout_changed", "Kalender meldet Treffer, aber die lesbaren Eventzeilen fehlen"
                        )
                    signature = hashlib.sha256(
                        "\n".join(
                            e.url + "|" + e.start.isoformat() + "|" + e.title for e in calendar["events"]
                        ).encode()
                    ).hexdigest()
                    if signature in calendar_hashes:
                        raise SourceError(
                            "pagination_repeated", "Kalender wiederholt dieselbe Seite; Pagination gestoppt"
                        )
                    calendar_hashes.add(signature)
                    calendar_pages += 1
                    range_pages[label] = range_pages.get(label, 0) + 1
                    parsed.events.extend(calendar["events"])
                    parsed.status = "supported" if calendar["events"] or calendar["total"] == 0 else "partial"
                    page["calendar"] = {k: v for k, v in calendar.items() if k != "events"}
                    progress = result.setdefault("calendar", {})
                    # An earlier failed range may already have created this dict with only "errors".
                    for key, default in {
                        "provider": "Lüneburg öffentlicher Kalender",
                        "target_weekend": weekend.isoformat(),
                        "loaded_rows": 0,
                        "rejected_rows": 0,
                        "reported_total": calendar["total"],
                        "pages": 0,
                    }.items():
                        progress.setdefault(key, default)
                    progress["pages"] += 1
                    progress.setdefault("ranges", {})[label] = {
                        "pages": range_pages[label],
                        "reported_total": calendar["total"],
                    }
                    progress["loaded_rows"] += calendar["rows"]
                    progress["rejected_rows"] += calendar["rejected_rows"]
                    progress["reported_total"] = calendar["total"]
                    progress["all_reported_rows_loaded"] = progress["loaded_rows"] >= calendar["total"]
                    # A listed period is not expanded into assumed daily openings.
                    for event in calendar["events"]:
                        if event.url not in detail_urls:
                            detail_urls.append(event.url)
                rss_events = khk_rss(fetched.body, fetched.mime, fetched.url)
                if rss_events:
                    parsed.events.extend(rss_events)
                    parsed.status = "supported"
                if parsed.events:
                    parsed.notes = [n for n in parsed.notes if not n.startswith("Keine belegbaren Event-Datensätze")]
                page.update(
                    {
                        "state": "parsed",
                        "parser_status": parsed.status,
                        "events_extracted": len(parsed.events),
                        "detail_links": len(parsed.links),
                        "notes": parsed.notes[:10],
                    }
                )
                notes.extend(n for n in parsed.notes if not n.startswith("Keine belegbaren Event-Datensätze"))
                for event in parsed.events:
                    if event.synthetic:
                        notes.append("Synthetischer Eventkandidat im Liveabruf verworfen")
                        continue
                    merge_event(
                        self.records,
                        record_event(event, source["id"], fetched.url, checked),
                    )
                if role == "root" and is_lue_calendar(source["url"]):
                    # Read the site's own public calendar with a verified, dynamically dated filter,
                    # one request series per day (Saturday first, then Sunday).
                    sunday = weekend + timedelta(days=1)
                    for day_label, day in reversed([("sat", weekend), ("sun", sunday)]):
                        request_url = calendar_request(day, end=day)
                        calendar_ranges[request_url] = (day, day, day_label)
                        queue.insert(0, (request_url, 1, "weekend_calendar"))
                    notes.append(
                        "Gezielter Kalender je Wochenendtag statt beliebiger erster Detailseiten; keine Fahrzeit-/Alterseignungsfilterung"
                    )
                elif role == "weekend_calendar" and calendar is not None:
                    offset = calendar["offset"] + PAGE_SIZE
                    limit = self.settings.calendar_pages * (2 if label == "both" else 1)
                    if calendar["rows"] == PAGE_SIZE and offset < calendar["total"] and range_pages[label] < limit:
                        next_url = calendar_request(first, offset, end=last)
                        calendar_ranges[next_url] = (first, last, label)
                        position = next(
                            (i for i, job in enumerate(queue) if job[2] != "weekend_calendar"), len(queue)
                        )
                        queue.insert(position, (next_url, 1, "weekend_calendar"))
                    elif range_pages[label] >= limit and offset < calendar["total"]:
                        notes.append(
                            "Kalender-Seitenlimit für "
                            + {"sat": "Samstag", "sun": "Sonntag"}.get(label, "das Wochenende")
                            + " erreicht; weitere Treffer des Anbieters nicht abgerufen"
                        )
                    if not any(job[2] == "weekend_calendar" for job in queue):
                        # Follow at most four distinct details after the bounded calendar pages.
                        queue.extend((link, 2, "detail") for link in detail_urls[:4] if link not in seen)
                elif depth == 0:
                    # Genuine internal event/feed links. External calendars require explicit configuration.
                    for link in hints.get("feeds", []) + parsed.links:
                        path = urlsplit(link).path.lower()
                        is_detail = bool(re.search(r"/(event|veranstaltung|events)/[^/]+", path))
                        is_feed = bool(re.search(r"\.(ics|rss|xml)$", path)) or link in hints.get("feeds", [])
                        if (
                            is_feed
                            and path.endswith("/feed/")
                            and not path.startswith(urlsplit(source["url"]).path.rstrip("/") + "/")
                        ):
                            # A WordPress blog/comment feed is not this event calendar's feed.
                            continue
                        if (
                            urlsplit(link).netloc == urlsplit(source["url"]).netloc
                            and (is_detail or is_feed)
                            and link not in seen
                        ):
                            queue.append((link, 1, "feed" if is_feed else "detail"))
                    for link in hints.get("external_calendars", []):
                        if link in allowed_calendars and link not in seen:
                            queue.insert(0, (link, 1, "external_calendar"))
                if hints.get("javascript_calendars"):
                    notes.extend(item["state"] for item in hints["javascript_calendars"])
                if role == "external_calendar" and not parsed.events and not hints.get("jsonld_blocks"):
                    notes.append(
                        "Öffentlicher externer Kalender geladen, aber nur JavaScript-App; im Testkit kein unbestätigter Datenimport"
                    )
                self.emit(
                    "      HTTP "
                    + str(fetched.status)
                    + " · "
                    + str(len(parsed.events))
                    + " Datensätze aus dieser Seite",
                    flush=True,
                )
            except SourceError as exc:
                page.update(
                    {
                        "state": "failed",
                        "error_code": exc.code,
                        "message": str(exc),
                        "http_status": exc.http_status or page["http_status"],
                    }
                )
                self.emit("      " + exc.code + ": " + str(exc), flush=True)
                if role == "weekend_calendar":
                    failed_label = calendar_ranges.get(url, (None, None, "both"))[2]
                    queue = [
                        job
                        for job in queue
                        if job[2] != "weekend_calendar" or calendar_ranges.get(job[0], (0, 0, "both"))[2] != failed_label
                    ]
                    result.setdefault("calendar", {}).setdefault("errors", {})[failed_label] = str(exc)
                    if failed_label in {"sat", "sun"} and not fallback_queued and exc.code == "calendar_filter_error":
                        # The provider did not confirm a single-day filter: use the proven weekend range.
                        fallback_queued = True
                        queue = [job for job in queue if job[2] != "weekend_calendar"]
                        fallback_url = calendar_request(weekend)
                        calendar_ranges[fallback_url] = (weekend, weekend + timedelta(days=1), "both")
                        queue.insert(0, (fallback_url, 1, "weekend_calendar"))
                        notes.append("Einzeltag-Filter vom Anbieter nicht bestätigt; Wochenendfilter mit mehr Seiten genutzt")
                    elif not any(job[2] == "weekend_calendar" for job in queue):
                        queue.extend((link, 2, "detail") for link in detail_urls[:4] if link not in seen)
                if depth == 0 or exc.code in {
                    "rate_limited",
                    "robots_unavailable",
                    "provider_delay",
                }:
                    break
            except Exception as exc:
                # Only type/code in shareable logs, no request headers, OS paths or Python tracebacks.
                page.update(
                    {
                        "state": "failed",
                        "error_code": "parser_error",
                        "message": "Parser-/Formatfehler: " + type(exc).__name__,
                    }
                )
                self.emit("      Parser-/Formatfehler: " + type(exc).__name__, flush=True)
        result["notes"] = list(dict.fromkeys(notes))[:15]
        if queue:
            result["coverage_limited"] = True
            result["notes"].append("Seiten-/Lauflimit: nicht alle entdeckten Detailseiten geprüft")

    def finalize_source(self, result):
        events = [e for e in self.records if result["id"] in e["source_ids"]]
        result["counts"] = classify_dates(events, self.now, self.settings.days, self.target_weekend)
        good = [p for p in result["pages"] if p.get("state") == "parsed"]
        errors = [p for p in result["pages"] if p.get("state") == "failed"]
        result["http_reachable"] = any(p.get("http_status") == 200 for p in result["pages"])
        result["events_found"] = bool(events)
        if events:
            result["state"] = "data_with_warnings" if errors or result.get("timeout") else "data_found"
            result["meaning"] = (
                "Belegte Termine erkannt; "
                + str(result["counts"]["in_window"])
                + " im Suchzeitraum. Keine Garantie der Familien-/Anreisetauglichkeit."
            )
        elif errors and not good:
            result["state"] = "fetch_failed"
            result["meaning"] = "Kein nutzbarer Abruf; nicht als erfolgreiche Datensammlung werten."
        elif good:
            hints = [p.get("hints", {}) for p in good]
            partial = any(
                h.get("embeds") or h.get("external_calendars") or h.get("javascript_calendars") for h in hints
            ) or any(p.get("detail_links") for p in good)
            result["state"] = "page_only" if partial else "no_events"
            result["meaning"] = (
                "Seite geladen, aber in dieser begrenzten Stichprobe keine belegbaren Termine extrahiert."
            )
        else:
            result["state"] = "not_tested"
            result["meaning"] = "Wegen Lauf-/Seitenlimit nicht oder nicht vollständig geprüft."
        result["completed_at"] = iso_now()

    async def run(self, sources):
        partial = False
        try:
            for index, source in enumerate(sources):
                result = {**source, "state": "started", "pages": [], "notes": []}
                self.results.append(result)
                remaining = self.settings.max_seconds - (time.monotonic() - self.monotonic_start)
                if remaining <= 0 or self.pages_used >= self.settings.max_total_pages:
                    result["notes"] = ["Gesamtlauf-/Seitenlimit erreicht"]
                    self.finalize_source(result)
                    partial = True
                    continue
                self.emit(
                    "\n[" + str(index + 1) + "/" + str(len(sources)) + "] " + source["title"],
                    flush=True,
                )
                try:
                    await asyncio.wait_for(
                        self._source(source, result),
                        timeout=min(remaining, self.settings.per_source_seconds),
                    )
                except TimeoutError:
                    result["timeout"] = True
                    result["notes"].append("Zeitlimit der Quelle erreicht; vorhandene Fakten bleiben im Bericht")
                    if result["pages"] and result["pages"][-1].get("state") == "started":
                        result["pages"][-1].update(
                            state="failed",
                            error_code="source_timeout",
                            message="Zeitlimit dieser Quelle erreicht",
                        )
                    partial = True
                finally:
                    self.finalize_source(result)
        except asyncio.CancelledError:
            partial = True
            if self.results:
                last = self.results[-1]
                if last.get("state") == "started":
                    last["notes"].append("Manuell abgebrochener Lauf")
                    self.finalize_source(last)
        tested_ids = {r["id"] for r in self.results}
        for source in sources:
            if source["id"] not in tested_ids:
                result = {
                    **source,
                    "state": "not_tested",
                    "pages": [],
                    "notes": ["Lauf vor dieser Quelle abgebrochen"],
                }
                self.finalize_source(result)
                self.results.append(result)
        events = sorted(self.records, key=lambda e: (e["start"], e["title"]))
        counts = classify_dates(events, self.now, self.settings.days, self.target_weekend)
        return {
            "kit_version": "0.3.0",
            "mode": "LIVE_PUBLIC_FETCH",
            "started_at": self.started,
            "completed_at": iso_now(),
            "elapsed_seconds": round(time.monotonic() - self.monotonic_start, 2),
            "partial": partial,
            "window_start": self.now.astimezone(TZ).date().isoformat(),
            "window_end": (self.now.astimezone(TZ).date() + timedelta(days=self.settings.days)).isoformat(),
            "next_weekend": (self.target_weekend or weekend_after(self.now.astimezone(TZ).date())).isoformat(),
            "counts": counts,
            "sources_with_events": sum(r.get("events_found", False) for r in self.results),
            "sources": self.results,
            "events": events,
            "http_trace": self.fetcher.trace,
            "limits": {
                "pages_per_source": self.settings.max_pages,
                "total_pages": self.settings.max_total_pages,
                "seconds": self.settings.max_seconds,
                "source_seconds": self.settings.per_source_seconds,
                "calendar_pages": self.settings.calendar_pages,
                "max_bytes": self.settings.max_bytes,
            },
            "limitations": [
                "Nur begrenzte Quellenstichprobe, kein vollständiger Veranstaltungskalender.",
                "Keine KI, kein HA, kein Routing, keine Preis- oder Alterseignungsabnahme.",
                "HTTP-Erreichbarkeit ist kein Beweis für auslesbare oder aktuelle Termine.",
                "Kalenderzeilen sind Termine, keine kuratierten Familienvorschläge. Mehrtageszeiträume bestätigen keine tägliche Öffnung.",
                "Unterschiedliche Angebote werden nach Original-URL/Titel gruppiert; mehrere einzelne Tages-/Zeitinstanzen bleiben erhalten.",
            ],
        }
