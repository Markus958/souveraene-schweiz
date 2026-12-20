"""Read verified federal press release metadata without guessing publication dates."""
from __future__ import annotations

import re
from datetime import date
from html.parser import HTMLParser
from urllib.parse import urlsplit

MONTHS = {name: i for i, name in enumerate(
    ("januar", "februar", "märz", "april", "mai", "juni", "juli", "august",
     "september", "oktober", "november", "dezember"), 1)}


def is_federal_notice(url: str) -> bool:
    p = urlsplit(url)
    host = p.hostname or ""
    return p.scheme == "https" and (host == "admin.ch" or host.endswith(".admin.ch")) and bool(
        re.fullmatch(r"/(?:de|fr|it|en)/newnsb/[A-Za-z0-9_-]+/?", p.path)
    )


class VisibleText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style", "noscript", "nav", "footer"}:
            self.skip += 1

    def handle_endtag(self, tag):
        if tag in {"script", "style", "noscript", "nav", "footer"}:
            self.skip = max(0, self.skip - 1)

    def handle_data(self, data):
        if not self.skip and data.strip():
            self.parts.append(data.strip())


def parse_federal_notice(html: str) -> dict:
    parser = VisibleText()
    parser.feed(html)
    text = re.sub(r"\s+", " ", " ".join(parser.parts))
    # The explicit public release label is evidence; dates in the body
    # (entry into force, deadlines etc.) are not publication dates.
    match = re.search(r"\bVeröffentlicht\s+am\s+(\d{1,2})\.\s*(\w+)\s+(20\d{2})\b", text, re.I)
    if not match:
        return {}
    day, month, year = match.groups()
    try:
        published = date(int(year), MONTHS[month.casefold()], int(day)).isoformat()
    except (KeyError, ValueError):
        return {}
    # Require an official press-release label near the publication date.
    if not re.search(r"\bMedienmitteilung\b", text[max(0, match.start()-120):match.end()], re.I):
        return {}
    body = text[match.end():]
    body = re.split(r"\b(?:Über uns|Social Media|Weitere Informationen|News abonnieren)\b", body, maxsplit=1)[0]
    if len(body.strip()) < 30:
        return {}
    return {"published_date": published, "article_text": body[:12000]}


def fetch_federal_notice(url: str, request) -> dict:
    if not is_federal_notice(url):
        return {}
    try:
        raw, final_url, status, _ = request(url, headers={"User-Agent": "Mozilla/5.0 (compatible; SouveraeneSchweizMonitor/1.0)", "Accept": "text/html"}, timeout=12)
        if status != 200 or not is_federal_notice(final_url):
            return {}
        if urlsplit(url).path.rstrip("/").split("/")[-1] != urlsplit(final_url).path.rstrip("/").split("/")[-1]:
            return {}
        return parse_federal_notice(raw.decode("utf-8", errors="replace"))
    except Exception:
        return {}
