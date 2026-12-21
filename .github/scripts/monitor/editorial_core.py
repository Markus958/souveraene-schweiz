"""Source-backed editorial core signals for strategy V1.2.

Shared by discovery and final selection so a relevant new fact cannot be
discarded merely because it has few generic keyword matches.
"""
from __future__ import annotations

import re
from urllib.parse import urlsplit

TOPICS = {
    "aussenhandel": r"freihandelsabkommen|freihandelsvertrag|freihandel.{0,40}(?:abkommen|unterzeichn)|marktzugang.{0,80}(?:medizinprodukte|dienstleistung)",
    "schweiz-eu": r"bilaterale iii|personenfreizügigkeit|personenfreizuegigkeit|meldeverfahren.{0,100}dienstleistung|schengen.acquis|eu.{0,35}dienstleistungserbring|dienstleistungserbring.{0,90}eu",
    "migration": r"asylstatistik|asylgesuche|zuwanderungsstatistik|migrationsstatistik|familiennachzug|bevölkerungsentwicklung",
    "bundesfinanzen": r"lohnmassnahmen|bundespersonal|mehrwertsteuergesetz|entlastungspaket|bundesbudget|bundesfinanzen|staatsausgaben",
    "verwaltung": r"datenstrategie|datenbewirtschaftung|publikationsrecht|verwaltungsdigitalisierung|bürokratieabbau|rahmenbedingungen.{0,70}lifescience",
    "foederalismus": r"entflechtung\s*27|aufgabenteilung.{0,70}(?:bund|kanton)|föderalismus|staendemehr|ständemehr",
    "gesundheitsfinanzen": r"kostenziel.{0,65}(?:gesundheit|krankenversicherung)|gesundheit.{0,80}kostenziel|kostenbremsinitiative",
    "transparenz": r"(?:finanzhilfe|subvention|öffentliche finanzierung).{0,100}(?:stiftung|ngo|organisation)|parlamentarische untersuchungskommission",
}
ACTION = re.compile(r"unterzeichn|beschliess|beschließ|beschloss|verabschied|genehmig|vereinbar|vereinfacht|eröffnet|vernehmlassung|tritt in kraft|legt.{0,30}fest|starten|startet|statistik|gesuche|teuerungsausgleich|neue.{0,45}(?:regel|strategie|zahlen|massnahmen)|änderung|reform|schlussbericht|verlängert|wird abgeschlossen", re.I)
SWISS = re.compile(r"\bschweiz\w*\b|\bbundesrat\w*\b|\bbundesverwaltung\b|\bbundespersonal\b|\b(?:nationalrat|ständerat|kanton\w*)\b", re.I)
COMPARISON = re.compile(r"schweiz als vorbild|ähnlich wie in der schweiz|vergleichbar mit der schweiz|orientiert sich an der schweiz", re.I)


def verified_swiss_source(source: dict) -> bool:
    sid = str(source.get("source_id") or source.get("id") or "")
    cls = source.get("source_class") or source.get("class")
    host = urlsplit(str(source.get("url") or "")).hostname or ""
    official = any(host == domain or host.endswith("." + domain)
                   for domain in ("admin.ch", "parlament.ch", "snb.ch", "finma.ch"))
    return bool(sid.startswith("ch-") and cls == "A" and official
                and source.get("official_release_verified"))


def core_signal(source: dict, headline: str = "") -> str | None:
    text = " ".join(str(v or "") for v in (
        headline, source.get("title"), source.get("subtitle"),
        source.get("article_text"), source.get("official_context"),
    )).casefold()
    if not ACTION.search(text):
        return None
    if not verified_swiss_source(source) and (not SWISS.search(text) or COMPARISON.search(text)):
        return None
    return next((name for name, pattern in TOPICS.items() if re.search(pattern, text)), None)


def core_event(item: dict) -> tuple[str | None, bool]:
    sources = [src for src in [item.get("source"), *(item.get("sources") or [])]
               if isinstance(src, dict)]
    for src in sources:
        if verified_swiss_source(src) and (topic := core_signal(src)):
            return topic, True
    for src in sources:
        if topic := core_signal(src, str(item.get("headline") or "")):
            return topic, False
    return None, False
