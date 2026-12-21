"""Read parliamentary news detail pages and extract source-backed scheduling signals."""
from __future__ import annotations

import re
from datetime import datetime, timezone
from urllib.parse import urlsplit, urlunsplit
from zoneinfo import ZoneInfo

from federal_notice import MONTHS, VisibleText

def is_parliament_news(url):
    p = urlsplit(str(url))
    return p.scheme == "https" and p.hostname in {"parlament.ch", "www.parlament.ch"} and bool(
        re.fullmatch(r"/de/services/news/Seiten/20\d{2}/[^/]+\.aspx", p.path, re.I))

def timeline_signals(text):
    # Signals require a Swiss-EU treaty anchor and a concrete timetable, not
    # a year mentioned in an unrelated budget or election story.
    if not re.search(r"bilaterale[n]?\s+iii|eu[-– ]vertr[äa]\w*|vertragspaket[^.!?]{0,80}\beu\b", text, re.I):
        return []
    signals = []
    for match in re.finditer(
        r"\b(?:volksabstimmung|urnengang|abstimmung)\b[^.!?]{0,100}?"
        r"\b(?:wohl|erst|voraussichtlich|wahrscheinlich|höchstwahrscheinlich|frühestens|dürfte|geplant|findet|stattfinden)\b[^.!?]{0,65}?\b(20\d{2})\b",
        text, re.I):
        year = int(match.group(1))
        signal = {"kind": "referendum_timing", "year": year, "certainty": "reported_forecast"}
        if signal not in signals:
            signals.append(signal)
    if re.search(r"\b(?:differenzbereinigung|bereinigung der differenzen|parlamentarisch abgeschlossen)\b[^.!?]{0,100}\b(?:nicht|erst|voraussichtlich|verschoben)\b", text, re.I):
        signals.append({"kind": "parliamentary_schedule", "certainty": "reported_schedule"})
    return signals

def timeline_summary(signals):
    parts = []
    for s in signals or []:
        if s.get("kind") == "referendum_timing" and isinstance(s.get("year"), int):
            parts.append(f"Laut Meldung wird der Urnengang für {s['year']} erwartet; kein festgesetzter Abstimmungstermin.")
        elif s.get("kind") == "parliamentary_schedule":
            parts.append("Die Meldung berichtet über den verzögerten parlamentarischen Zeitplan.")
    return " ".join(dict.fromkeys(parts))

def parse_parliament_news(html):
    parser = VisibleText()
    parser.feed(html)
    text = re.sub(r"\s+", " ", " ".join(parser.parts))
    stamp = re.search(r"\b(?:Montag|Dienstag|Mittwoch|Donnerstag|Freitag|Samstag|Sonntag),?\s+(\d{1,2})\.\s+(\w+)\s+(20\d{2})\s+(\d{1,2})[h:]([0-5]\d)\b", text, re.I)
    if not stamp:
        return {}
    day, month, year, hour, minute = stamp.groups()
    try:
        date = datetime(int(year), MONTHS[month.casefold()], int(day), int(hour), int(minute), tzinfo=ZoneInfo("Europe/Zurich")).astimezone(timezone.utc)
    except (KeyError, ValueError):
        return {}
    body = text[stamp.end():].strip()
    body = re.split(r"\b(?:Expression Console|Services Kontakt News Agenda|Mehr von uns)\b", body, maxsplit=1)[0]
    if len(body) < 50:
        return {}
    return {"published_at": date.isoformat(), "article_text": body[:24000],
            "is_sda": bool(re.match(r"SDA[- ]Meldung\b", body, re.I)),
            "parliament_timeline": timeline_signals(body)}

def fetch_parliament_news(url, request):
    if not is_parliament_news(url):
        return {}
    try:
        # A canonical identity drops www, but the Parliamentary Services
        # content endpoint uses www.parlament.ch. Never use the identity as
        # the network host (the bare host can serve a different response).
        parsed = urlsplit(url)
        original = urlunsplit(("https", "www.parlament.ch", parsed.path, parsed.query, ""))
        raw, final, status, _ = request(original, headers={
            "User-Agent": "Mozilla/5.0", "Accept": "text/html",
            "Accept-Language": "de-CH,de;q=0.9"}, timeout=15)
        if status != 200 or not is_parliament_news(final) or urlsplit(url).path.casefold() != urlsplit(final).path.casefold():
            return {}
        return parse_parliament_news(raw.decode("utf-8", errors="replace"))
    except Exception:
        return {}

def enrich_parliament_finding(finding, detail):
    if not detail:
        finding["parliament_detail_status"] = "unavailable"
    else:
        finding.update({k: detail[k] for k in ("published_at", "article_text", "parliament_timeline")})
        finding.update(parliament_detail_status="verified", publication_date_status="known")
    # The RSS label is sufficient evidence of a media report even if the
    # article itself is temporarily inaccessible.
    if detail.get("is_sda") or re.match(r"SDA[- ]Meldung\b", str(finding.get("title") or ""), re.I):
        # The parliamentary site is the host, not the author of an SDA report.
        original = dict(finding.get("original_source") or {})
        original.update(name="Keystone-SDA (auf parlament.ch)", source_type="medienbericht", **{"class": "B"},
                        source_usage={"independent_factcheck_eligible": False, "legal_claim_preferred": False,
                                      "note": "SDA-Bericht, keine amtliche Primärquelle."})
        finding.update(original_source=original, source_name=original["name"],
                       source_type="medienbericht", source_class="B", source_usage=original["source_usage"])
    return finding

