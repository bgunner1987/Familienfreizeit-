"""Bounded multi-format extraction; publication dates are never event dates."""

import json
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from io import BytesIO
from urllib.parse import urljoin, urlsplit
from zoneinfo import ZoneInfo

from dateutil.rrule import rrulestr
from lxml import etree, html
from pydantic import ValidationError
from pypdf import PdfReader

from .costs import extract_price
from .models import Event, Price

TZ = ZoneInfo("Europe/Berlin")


def clean(value):
    if not isinstance(value, str):
        return ""
    return re.sub(r"\s+", " ", html.fromstring("<div>" + value[:30000] + "</div>").text_content()).strip()


def local_datetime(value: str, tz=TZ):
    value = value.strip().replace("Z", "+00:00")
    dt = datetime.fromisoformat(value)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=tz)
        # Reject nonexistent local wall time; choose first fold for an ambiguous time.
        if dt.astimezone(UTC).astimezone(tz).replace(tzinfo=None) != dt.replace(tzinfo=None):
            raise ValueError("Nicht existierende Ortszeit (Sommerzeit)")
    return dt.astimezone(TZ)


def walk_json(value):
    if isinstance(value, dict):
        yield value
        for key in ("@graph", "itemListElement", "item", "subEvent", "events"):
            if key in value:
                yield from walk_json(value[key])
    elif isinstance(value, list):
        for child in value[:1000]:
            yield from walk_json(child)


@dataclass
class Parsed:
    events: list[Event] = field(default_factory=list)
    links: list[str] = field(default_factory=list)
    status: str = "unsupported"
    notes: list[str] = field(default_factory=list)
    text: str = ""


def structured_event(data, url):
    start_raw = data.get("startDate") or data.get("dtstart")
    if not isinstance(start_raw, str):
        raise ValueError("Kein Veranstaltungsbeginn")
    loc = data.get("location") or {}
    if isinstance(loc, list):
        loc = loc[0] if loc else {}
    if isinstance(loc, str):
        location, lat, lon = clean(loc), None, None
    else:
        address = loc.get("address", {})
        if isinstance(address, dict):
            addr = ", ".join(
                str(address.get(k, "")) for k in ("streetAddress", "postalCode", "addressLocality") if address.get(k)
            )
        else:
            addr = clean(address)
        location = ", ".join(x for x in [clean(loc.get("name", "")), addr] if x)
        geo = loc.get("geo") or {}
        lat, lon = geo.get("latitude"), geo.get("longitude")
    title = clean(data.get("name", ""))
    price = extract_price(clean(data.get("description", "")), url)
    if data.get("isAccessibleForFree") is True:
        price = Price(free=True, evidence="isAccessibleForFree: true", url=url)
    offers = data.get("offers") or {}
    if isinstance(offers, list):
        offers = offers[0] if offers else {}
    if (
        isinstance(offers, dict)
        and str(offers.get("price", "")) in {"0", "0.0", "0.00"}
        and offers.get("priceCurrency", "EUR") == "EUR"
    ):
        price = Price(free=True, evidence="offers.price: 0 EUR", url=url)
    status = str(data.get("eventStatus", "")).lower()
    organizer = data.get("organizer", {})
    if isinstance(organizer, list):
        organizer = organizer[0] if organizer else {}
    return Event(
        title=title,
        description=clean(data.get("description", ""))[:6000],
        url=urljoin(url, data.get("url") or url),
        location=location,
        organizer=clean(organizer.get("name", "") if isinstance(organizer, dict) else organizer),
        start=local_datetime(start_raw),
        end=local_datetime(data["endDate"]) if data.get("endDate") else None,
        all_day=len(start_raw) <= 10,
        uid=str(data.get("@id", ""))[:500],
        lat=lat,
        lon=lon,
        status="cancelled" if "cancel" in status else "postponed" if "postpon" in status else "scheduled",
        price=price,
        evidence=f"{title} | {start_raw} | {location}"[:1500],
        method="jsonld",
        confidence=0.98,
        synthetic=data.get("synthetic") is True,
    )


def parse_json(data, url):
    events = []
    for node in walk_json(data):
        types = node.get("@type", [])
        if isinstance(types, str):
            types = [types]
        if not any(t.endswith("Event") for t in types):
            continue
        try:
            events.append(structured_event(node, url))
        except (ValidationError, ValueError, TypeError, KeyError):
            continue
    return events


def parse_html(body, url):
    tree = html.fromstring(body, base_url=url)
    tree.make_links_absolute(base_url=url, resolve_base_href=True)
    out = Parsed()
    for node in tree.xpath('//script[@type="application/ld+json"]')[:80]:
        try:
            out.events.extend(parse_json(json.loads(node.text or "{}"), url))
        except (ValueError, RecursionError, TypeError):
            out.notes.append("Ungültiges JSON-LD verworfen")
    # Generic schema.org microdata, independent of a site's CSS layout.
    for node in tree.xpath('//*[@itemscope and contains(@itemtype,"Event")]')[:150]:
        values = {"@type": "Event"}
        for child in node.xpath(".//*[@itemprop]"):
            key = child.get("itemprop")
            if key in {
                "name",
                "startDate",
                "endDate",
                "description",
                "url",
                "location",
            }:
                values[key] = (
                    child.get("content") or child.get("datetime") or child.get("href") or clean(child.text_content())
                )
        try:
            out.events.append(structured_event(values, url))
        except (ValueError, TypeError, ValidationError):
            out.notes.append("Unvollständige Event-Microdaten")
    # Events Manager adapter (also used by KHK); generic structured paths remain available.
    for node in tree.xpath(
        '//*[contains(concat(" ",normalize-space(@class)," ")," em-event ") and contains(concat(" ",normalize-space(@class)," ")," em-item ")]'
    )[:150]:

        def class_text(cls, node=node):
            return " ".join(
                clean(n.text_content())
                for n in node.xpath(f'.//*[contains(concat(" ",normalize-space(@class)," ")," {cls} ")]')
            )

        name = class_text("em-item-title")
        day, clock, place = (
            class_text("em-event-date"),
            class_text("em-event-time"),
            class_text("em-event-location"),
        )
        match = re.search(r"(\d{2})/(\d{2})/(\d{4})", day)
        links = node.xpath(".//h3/a/@href")
        try:
            if match and name and place:
                event_clock = clock[:5] if re.match(r"^\d\d:\d\d", clock) else "00:00"
                start = f"{match[3]}-{match[2]}-{match[1]}T{event_clock}"
                out.events.append(
                    Event(
                        title=name,
                        description=class_text("em-item-desc")[:1000],
                        url=urljoin(url, links[0]) if links else url,
                        location=place,
                        start=local_datetime(start),
                        all_day=not bool(clock),
                        evidence=f"{name} | {day} | {clock} | {place}"[:1500],
                        price=extract_price(
                            node.text_content(),
                            urljoin(url, links[0]) if links else url,
                        ),
                        method="html-events-manager",
                        confidence=0.95,
                    )
                )
        except (ValueError, ValidationError):
            out.notes.append("HTML-Event mit ungültigem Datum verworfen")
    # Events Manager detail pages have a labelled start and location, but no em-item container.
    if not out.events and "khk-bleckede.de" == urlsplit(url).hostname.removeprefix("www."):
        days = tree.xpath('//*[contains(@class,"em-event-date")]/text()')
        clocks = tree.xpath('//*[contains(@class,"em-event-time")]/text()')
        places = tree.xpath('//*[contains(@class,"em-event-location")]')
        headings = tree.xpath("//h1")
        day_text = " ".join(days)
        match = re.search(r"(\d{2})/(\d{2})/(\d{4})", day_text)
        if match and places and headings:
            clock_match = re.search(r"\d\d:\d\d", " ".join(clocks))
            start_text = f"{match[3]}-{match[2]}-{match[1]}T{clock_match[0] if clock_match else '00:00'}"
            place = clean(places[0].text_content())
            title = clean(headings[0].text_content())
            try:
                out.events.append(
                    Event(
                        title=title,
                        url=url,
                        location=place,
                        start=local_datetime(start_text),
                        all_day=not bool(clock_match),
                        evidence=f"{title} | {start_text} | {place}"[:1500],
                        method="html-em-detail",
                        confidence=0.96,
                    )
                )
            except (ValueError, ValidationError):
                out.notes.append("Detailtermin unvollständig")
    # Explicit year/date and adjacent place on Dahlenburg's editorial notice; no year inference.
    if urlsplit(url).hostname in {"www.dahlenburg.de", "dahlenburg.de"}:
        for node in tree.xpath('//div[contains(@class,"AccordionArticle-content")]'):
            paragraphs = node.xpath("./p")
            for n, paragraph in enumerate(paragraphs[:-1]):
                title_nodes = paragraph.xpath(".//strong")
                if not title_nodes:
                    continue
                title = clean(title_nodes[0].text_content())
                context = clean(paragraph.text_content())
                timing = clean(paragraphs[n + 1].text_content())
                dm = re.search(r"(\d{1,2})\.(\d{1,2})\.(\d{4}).*?(\d\d?:\d\d)", timing)
                place_match = re.search(r"\(([^)]+)\)", context)
                if dm and place_match:
                    try:
                        start_text = f"{dm[3]}-{int(dm[2]):02d}-{int(dm[1]):02d}T{dm[4].zfill(5)}"
                        out.events.append(
                            Event(
                                title=title,
                                url=url,
                                location=place_match[1],
                                start=local_datetime(start_text),
                                evidence=f"{title} | {timing} | {place_match[1]}"[:1500],
                                method="html-dahlenburg-notice",
                                confidence=0.9,
                            )
                        )
                    except (ValueError, ValidationError):
                        pass
    # A generic article is accepted only with event-labelled time plus explicit location.
    for node in tree.xpath("//article[.//time[@datetime]]")[:100]:
        times = node.xpath('.//time[@datetime and (@itemprop="startDate" or @data-event-start)]/@datetime')
        places = node.xpath('.//*[@itemprop="location" or @data-event-location]/text()')
        headings = node.xpath(".//h1|.//h2|.//h3")
        if times and places and headings:
            try:
                out.events.append(
                    Event(
                        title=clean(headings[0].text_content()),
                        url=url,
                        location=clean(places[0]),
                        start=local_datetime(times[0]),
                        evidence=f"{clean(headings[0].text_content())} | {times[0]} | {clean(places[0])}",
                        method="html-semantic",
                    )
                )
            except (ValueError, ValidationError):
                pass
    # Follow event detail pages, rel-next pagination and embedded public calendars only.
    candidates = tree.xpath('//a/@href | //iframe/@src | //link[@rel="alternate"]/@href')
    current = urlsplit(url)
    for href in candidates[:2000]:
        full = urljoin(url, href).split("#")[0]
        p = urlsplit(full)
        if p.scheme not in {"http", "https"}:
            continue
        is_feed = bool(re.search(r"\.(ics|rss|xml|pdf)(\?|$)", full, re.IGNORECASE))
        is_detail = any(
            s in p.path.lower()
            for s in (
                "/event/",
                "/veranstaltung/",
                "/events/",
                "/veranstaltungen/",
                "/poi/",
                "/page/",
            )
        )
        if (p.netloc == current.netloc and (is_detail or is_feed)) or (is_feed and p.netloc == current.netloc):
            if full != url and full not in out.links:
                out.links.append(full)
    out.links.sort(
        key=lambda link: (
            0
            if re.search(r"/(event|veranstaltung)/", urlsplit(link).path)
            else 1
            if re.search(r"\.(ics|rss|xml)(\?|$)", link)
            else 2
        )
    )
    if tree.xpath("//iframe"):
        out.notes.append(
            "Eingebetteter Kalender: eigene öffentliche URL separat freigeben; kein automatisches Cross-Domain-Crawling"
        )
    for el in tree.xpath("//script|//style|//nav|//footer|//header"):
        el.drop_tree()
    out.text = clean(tree.text_content())[:24000]
    # Editorial pages: parse independent explicit full-date blocks; yearless lists stay unsupported.
    if not out.events:
        for node in tree.xpath('//section|//article|//div[@class="ce-bodytext"]')[:150]:
            text = clean(node.text_content())
            if 20 < len(text) < 2200:
                out.events.extend(parse_text(text, url))
    out.status = "supported" if out.events else "partial" if out.links or out.notes else "unsupported"
    if not out.events:
        out.notes.append("Keine belegbaren Event-Datensätze erkannt; Detailseite/ICS wählen oder manuell erfassen")
    unique: dict[tuple[str, str, str], Event] = {}
    for event in out.events:
        key = (
            event.title.casefold(),
            event.location.casefold(),
            event.start.isoformat(),
        )
        if key not in unique or event.confidence > unique[key].confidence:
            unique[key] = event
    out.events = list(unique.values())
    return out


def ics_datetime(key, value):
    tz_match = re.search(r"TZID=([^;:]+)", key)
    tz = ZoneInfo(tz_match[1]) if tz_match else TZ
    if re.fullmatch(r"\d{8}", value):
        dt = datetime.strptime(value, "%Y%m%d")
    else:
        dt = datetime.strptime(value.rstrip("Z"), "%Y%m%dT%H%M%S")
    return local_datetime(dt.isoformat(), ZoneInfo("UTC") if value.endswith("Z") else tz)


def parse_ics(body, url, window_start=None, window_end=None):
    text = re.sub(r"\r?\n[ \t]", "", body.decode("utf-8-sig", "replace"))
    window_start = window_start or datetime.now(TZ) - timedelta(days=7)
    window_end = window_end or window_start + timedelta(days=120)
    out = Parsed(status="partial")
    for block in re.findall(r"BEGIN:VEVENT\s*(.*?)END:VEVENT", text, re.DOTALL)[:300]:
        fields: dict[str, list[tuple[str, str]]] = {}
        for line in block.splitlines():
            if ":" in line:
                key, val = line.strip().split(":", 1)
                fields.setdefault(key.split(";", 1)[0], []).append(
                    (
                        key,
                        val.replace("\\n", " ").replace("\\,", ",").replace("\\;", ";"),
                    )
                )

        def val(key, default="", fields=fields):
            return fields.get(key, [("", default)])[0][1]

        try:
            start_key, start_value = fields["DTSTART"][0]
            start = ics_datetime(start_key, start_value)
            end = ics_datetime(*fields["DTEND"][0]) if "DTEND" in fields else None
            duration = (end - start) if end else timedelta(0)
            recurrence = val("RRULE")
            starts = [start]
            if recurrence:
                if not re.search(r"(?:^|;)FREQ=(DAILY|WEEKLY|MONTHLY|YEARLY)(?:;|$)", recurrence):
                    raise ValueError("Zu dichte Wiederholung; keine unbegrenzte Minuten-/Sekundenexpansion")
                # xafter iterates lazily; cap even malicious secondly rules.
                rule = rrulestr(recurrence, dtstart=start)
                starts = []
                for n, dt in enumerate(rule.xafter(window_start, inc=True)):
                    if dt > window_end or n >= 300:
                        break
                    starts.append(dt)
                if len(starts) >= 300:
                    out.notes.append("Wiederholungslimit erreicht")
            exdates: set[str] = set()
            for k, v in fields.get("EXDATE", []):
                exdates.update(ics_datetime(k, d).isoformat() for d in v.split(","))
            for k, v in fields.get("RDATE", []):
                starts.extend(ics_datetime(k, d) for d in v.split(",")[:100])
            for dt in starts[:400]:
                if dt.isoformat() in exdates:
                    continue
                item_end = dt + duration if end else None
                if "VALUE=DATE" in start_key and item_end:
                    item_end -= timedelta(microseconds=1)  # DTEND is exclusive
                event_url = val("URL", url)
                out.events.append(
                    Event(
                        title=val("SUMMARY"),
                        url=urljoin(url, event_url),
                        location=val("LOCATION"),
                        description=val("DESCRIPTION")[:6000],
                        start=dt,
                        end=item_end,
                        all_day="VALUE=DATE" in start_key or len(start_value) == 8,
                        uid=val("UID"),
                        recurrence=recurrence,
                        status="cancelled" if val("STATUS").upper() == "CANCELLED" else "scheduled",
                        evidence=f"{val('SUMMARY')} | {start_value} | {val('LOCATION')}"[:1500],
                        method="ics",
                        confidence=0.99,
                    )
                )
        except (ValueError, TypeError, KeyError, ValidationError, OverflowError):
            out.notes.append("Ungültiger/unvollständiger ICS-Eintrag verworfen")
    out.status = "supported" if out.events else "unsupported"
    return out


def parse_text(text, url):
    # Conservative portable fallback for PDF/plaintext: explicit labelled date/time/location.
    events = []
    for block in re.split(r"\n\s*\n|(?=Veranstaltung:) ", text)[:200]:
        date_match = re.search(
            r"(?:Datum|Termin):\s*(\d{1,2})[./](\d{1,2})[./](\d{4})",
            block,
            re.IGNORECASE,
        )
        place = re.search(r"(?:Ort|Veranstaltungsort):\s*([^\n|]{2,160})", block, re.IGNORECASE)
        title = re.search(r"(?:Titel|Veranstaltung):\s*([^\n|]{2,250})", block, re.IGNORECASE)
        clock = re.search(r"(?:Uhrzeit|Beginn):\s*(\d\d?:\d\d)", block, re.IGNORECASE)
        if not (date_match and place and title):
            continue
        try:
            start = f"{date_match[3]}-{int(date_match[2]):02d}-{int(date_match[1]):02d}T{clock[1].zfill(5) if clock else '00:00'}"
            events.append(
                Event(
                    title=clean(title[1]),
                    url=url,
                    location=clean(place[1]),
                    start=local_datetime(start),
                    evidence=block[:1500],
                    method="labelled-text",
                    confidence=0.8,
                    all_day=not bool(clock),
                )
            )
        except (ValueError, ValidationError):
            continue
    return events


def parse(body: bytes, mime: str, url: str, **kwargs):
    if len(body) > 2_000_000:
        raise ValueError("Parser-Maximalgröße überschritten")
    if "calendar" in mime or body.lstrip().startswith(b"BEGIN:VCALENDAR"):
        return parse_ics(body, url, **kwargs)
    if mime == "application/pdf":
        text = bounded_pdf_text(body)
        events = parse_text(text, url)
        return Parsed(
            events,
            status="supported" if events else "partial",
            text=text[:24000],
            notes=["PDF: nur explizit bezeichnete Fakten; Layout kann abweichen"],
        )
    if "json" in mime:
        events = parse_json(json.loads(body), url)
        return Parsed(events, status="supported" if events else "unsupported")
    if "xml" in mime and "html" not in mime:
        root = etree.fromstring(
            body,
            etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False),
        )
        events = []
        for item in root.xpath('//*[local-name()="item" or local-name()="entry"]')[:200]:

            def vals(key, item=item):
                return item.xpath(f'.//*[local-name()="{key}"]/text()')

            # RSS pubDate/Atom published is intentionally excluded.
            start = vals("startDate") or vals("dtstart")
            place = vals("location")
            if not start or not place:
                continue
            try:
                events.append(
                    Event(
                        title=(vals("title") or [""])[0],
                        start=local_datetime(start[0]),
                        location=place[0],
                        url=urljoin(url, (vals("link") or [url])[0]),
                        evidence=etree.tostring(item, encoding="unicode")[:1500],
                        method="rss-event",
                    )
                )
            except (ValueError, ValidationError):
                continue
        return Parsed(
            events,
            status="supported" if events else "partial",
            notes=["Publikationsdaten sind keine Veranstaltungstermine"],
        )
    return parse_html(body, url)


def parse_destinations(body: bytes, mime: str, url: str):
    """Small structured POI import. No guessed address/coordinates from arbitrary prose."""
    from .models import Destination

    documents = []
    if "json" in mime:
        documents = [json.loads(body)]
    elif "html" in mime:
        tree = html.fromstring(body)
        for script in tree.xpath('//script[@type="application/ld+json"]')[:50]:
            try:
                documents.append(json.loads(script.text or "{}"))
            except ValueError:
                continue
    result = []
    accepted = {
        "TouristAttraction",
        "Museum",
        "Zoo",
        "Park",
        "SportsActivityLocation",
        "AmusementPark",
        "Aquarium",
    }
    for document in documents:
        for node in walk_json(document):
            types = node.get("@type", [])
            if isinstance(types, str):
                types = [types]
            if not accepted.intersection(types):
                continue
            address = node.get("address") or {}
            if not isinstance(address, dict):
                continue
            place = ", ".join(
                str(address[k]) for k in ("streetAddress", "postalCode", "addressLocality") if address.get(k)
            )
            name = clean(node.get("name", ""))
            geo = node.get("geo") or {}
            try:
                result.append(
                    Destination(
                        title=name,
                        url=urljoin(url, node.get("url") or url),
                        location=place,
                        description=clean(node.get("description", ""))[:1000],
                        lat=geo.get("latitude"),
                        lon=geo.get("longitude"),
                        evidence=f"{name} | {place}"[:1500],
                        opening_note="Öffnungszeiten beim Veranstalter prüfen",
                    )
                )
            except (ValueError, ValidationError, TypeError):
                continue
    return result


def _pdf_worker(body, connection):
    try:
        import resource

        resource.setrlimit(resource.RLIMIT_AS, (512 * 1024 * 1024, 512 * 1024 * 1024))
        resource.setrlimit(resource.RLIMIT_CPU, (8, 8))
        reader = PdfReader(BytesIO(body), strict=True)
        if len(reader.pages) > 30:
            raise ValueError("PDF zu viele Seiten")
        text = "\n".join((p.extract_text() or "")[:16000] for p in reader.pages[:30])[:80000]
        connection.send((True, text))
    except Exception as exc:
        connection.send((False, type(exc).__name__))
    finally:
        connection.close()


def bounded_pdf_text(body):
    import multiprocessing

    ctx = multiprocessing.get_context("spawn")
    parent, child = ctx.Pipe(duplex=False)
    process = ctx.Process(target=_pdf_worker, args=(body, child), daemon=True)
    process.start()
    child.close()
    try:
        if not parent.poll(12):
            raise ValueError("PDF-Zeitlimit überschritten")
        try:
            good, text = parent.recv()
        except EOFError:
            raise ValueError("PDF-Schutzlimit erreicht") from None
        if not good:
            raise ValueError("PDF konnte innerhalb der Schutzlimits nicht gelesen werden")
        return text
    finally:
        parent.close()
        process.join(timeout=0.2)
        if process.is_alive():
            process.terminate()
            process.join(timeout=1)
