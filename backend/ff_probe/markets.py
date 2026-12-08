"""Small verified public market adapters. Seller fees are never visitor admission."""

import re
from datetime import datetime
from urllib.parse import urlsplit

from lxml import html
from ff_core.models import Event
from ff_core.parsers import local_datetime

MONTHS = {
    "januar": 1,
    "februar": 2,
    "märz": 3,
    "april": 4,
    "mai": 5,
    "juni": 6,
    "juli": 7,
    "august": 8,
    "september": 9,
    "oktober": 10,
    "november": 11,
    "dezember": 12,
}


def plain(node):
    return " ".join(" ".join(node.itertext()).split())


def public_market_events(body, mime, url):
    if "html" not in mime:
        return []
    host = urlsplit(url).hostname
    if host not in {
        "www.marktcom.de",
        "marktcom.de",
        "www.pk.lueneburg.de",
        "archepark-lueneburg.de",
        "www.archepark-lueneburg.de",
    }:
        return []
    tree = html.fromstring(body, base_url=url)
    tree.make_links_absolute(base_url=url, resolve_base_href=True)
    events = []
    if host in {"www.marktcom.de", "marktcom.de"}:
        for node in tree.xpath('//*[contains(concat(" ",normalize-space(@class)," ")," eventname ")]')[:60]:
            links = node.xpath('.//a[contains(@href,"/veranstaltung/")]')
            if not links:
                continue
            row = node.getparent().getparent()
            full = plain(row)
            date_match = re.search(r"\b(\d{2}\.\d{2}\.\d{4})\b", full)
            places = row.xpath('.//*[contains(@class,"text-right") or @class="d-md-none"]')
            if date_match and places:
                try:
                    start = datetime.strptime(date_match[1], "%d.%m.%Y").date()
                    events.append(
                        Event(
                            title=plain(links[0]),
                            url=links[0].get("href"),
                            location=plain(places[0]),
                            start=local_datetime(start.isoformat()),
                            all_day=True,
                            evidence=f"{plain(links[0])} | {date_match[1]} | {plain(places[0])}",
                            method="html-marktcom-date-row",
                            confidence=0.9,
                        )
                    )
                except ValueError:
                    continue
    elif host == "www.pk.lueneburg.de":
        titles = tree.xpath('//h1[contains(@class,"event-title")]')
        dates = tree.xpath('//*[contains(@class,"event-date")]')
        places = tree.xpath('//*[contains(@class,"event-text")]/h5')
        if titles and dates and places:
            raw = plain(dates[0])
            m = re.fullmatch(
                r"(\d{1,2})\.\s*(\w+)\s+(20\d{2})\s*,\s*(\d{1,2}:\d{2})\s+bis\s+(\d{1,2}:\d{2})\s+Uhr", raw
            )
            if m and m[2].casefold() in MONTHS:
                day = f"{m[3]}-{MONTHS[m[2].casefold()]:02d}-{int(m[1]):02d}"
                events.append(
                    Event(
                        title=plain(titles[0]),
                        url=url,
                        location=plain(places[0]),
                        start=local_datetime(day + "T" + m[4]),
                        end=local_datetime(day + "T" + m[5]),
                        evidence=f"{plain(titles[0])} | {raw} | {plain(places[0])}"[:1500],
                        method="html-official-pkl-event",
                        confidence=0.97,
                    )
                )
    else:
        # One explicitly dated notice, not images, footer year, or a yearly recurrence guess.
        paragraphs = tree.xpath('//*[contains(@class,"scriptor-paragraph")]')
        for node in paragraphs[:50]:
            raw = plain(node)
            m = re.search(r"Wintermarkt am (\d{2}\.\d{2}\.20\d{2})\s+von\s+(\d{1,2})-(\d{1,2}) Uhr", raw)
            page = plain(tree)
            place = re.search(r"Arche-Park Lüneburg\s+Ochtmisser Kirchsteig 69.{0,80}?21339 Lüneburg", page)
            if m and place:
                day = datetime.strptime(m[1], "%d.%m.%Y").date().isoformat()
                events.append(
                    Event(
                        title="Wintermarkt im Arche-Park Lüneburg",
                        url=url,
                        location=place[0],
                        start=local_datetime(day + f"T{int(m[2]):02d}:00"),
                        end=local_datetime(day + f"T{int(m[3]):02d}:00"),
                        evidence=raw + " | " + place[0],
                        method="html-official-arche-notice",
                        confidence=0.96,
                    )
                )
    return events


def normalize_market_precision(events, url):
    # This directory emits midnight for date-only entries; don't present it as an opening time.
    if urlsplit(url).hostname in {"meine-flohmarkt-termine.de", "www.meine-flohmarkt-termine.de"}:
        for event in events:
            if event.start.hour == 0 and event.start.minute == 0:
                event.all_day = True
    return events
