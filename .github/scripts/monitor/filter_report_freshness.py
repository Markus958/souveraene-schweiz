from __future__ import annotations

import json
import os
import re
import ssl
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, date, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import urlparse
from editorial_core import core_event
from federal_notice import is_federal_notice, parse_federal_notice, fetch_federal_notice
from fetch import _request
from parliament_news import is_parliament_news, fetch_parliament_news, timeline_summary
from url_identity import canonical_url
from zoneinfo import ZoneInfo

ZURICH = ZoneInfo("Europe/Zurich")
USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/153 Safari/537.36"
REPORT_DIR = Path("data/monitor/reports")
PENDING_PATH = Path("data/monitor/state/authority_pending.json")

DATE_PATTERNS = (
    re.compile(r'"datePublished"\s*:\s*"([^"]+)"', re.I),
    re.compile(r'property=["\']article:published_time["\'][^>]*content=["\']([^"\']+)', re.I),
    re.compile(r'name=["\']date["\'][^>]*content=["\']([^"\']+)', re.I),
)
UPDATE_PATTERNS = (
    re.compile(r'"dateModified"\s*:\s*"([^"]+)"', re.I),
    re.compile(r'property=["\']article:modified_time["\'][^>]*content=["\']([^"\']+)', re.I),
)

CORE_RELEVANCE_TERMS = {
    "vertragspaket", "eu-paket", "integrationsvertrag", "schweiz–eu", "schweiz-eu",
    "stromabkommen", "personenfreizügigkeit", "personenfreizuegigkeit", "souveränität", "souveraenitaet",
    "eu-verfahren", "eu-parlament", "afet", "2025/0162",
    "ahv", "13. ahv", "mehrwertsteuer", "mwst", "staatsfinanzen", "bundeshaushalt",
    "ubs", "finma", "snb", "credit suisse", "bankenregulierung",
    "f-35", "f35", "patriot", "air2030", "bodluv", "beschaffung",
    "migration", "zuwanderung", "asyl", "abschiebung", "rückkehr", "rueckkehr",
    "referendum", "abstimmung", "volksinitiative", "ständemehr", "staendemehr",
    "regulierung", "marktzugang", "versorgungssicherheit", "importabhängigkeit", "importabhaengigkeit",
    # A Federal Council succession is a Swiss federal political decision, not
    # a generic party profile. Match the specific context, not every mention
    # of a party or the Federal Council.
    "bundesratskandidatur", "bundesratsnachfolge", "bundesratswahl", "nachfolge im bundesrat",
    "staatsausgaben", "steuererhöhung", "steuererhoehung", "subvention", "vollzug", "fehlsteuerung",
    "pensionskasse", "cyberangriff", "citysoftnet", "srg", "medienabgabe", "postfinance", "mercosur",
}

MEDIUM_RELEVANCE_TERMS = {
    "bundesrat", "nationalrat", "ständerat", "staenderat", "parlament", "finanzierung", "kosten",
    "milliarden", "steuern", "armee", "energie", "wettbewerb", "verwaltung", "freihandel",
    "wohnungsmarkt", "bildung", "pisa", "service public", "staatsunternehmen",
}

WEAK_ONLY_TERMS = {
    "schweiz-bezug", "schweiz", "rüstung", "ruestung", "sicherheit", "svp", "sp", "fdp",
    "die mitte", "grüne", "gruene", "glp", "partei", "politik",
}

NOVELTY_ACTION_TERMS = (
    "beschliesst", "beschloss", "beschlossen", "entscheid", "entscheidet", "entscheidet sich",
    "stimmt", "stimmte", "lehnt ab", "stellt sich gegen", "beantragt", "fordert", "verabschiedet",
    "genehmigt", "kündigt an", "kuendigt an", "tritt in kraft", "einigt sich", "vereinbart",
    "senkt", "erhöht", "erhoeht", "streicht", "kürzt", "kuerzt", "stoppt", "verschiebt",
    "legt vor", "veröffentlicht", "veroeffentlicht", "präsentiert", "praesentiert", "revidiert",
    "warnt", "bestätigt", "bestaetigt", "kandidiert", "kandidatur", "mehrheit", "knappes ja",
)

LOW_NOVELTY_MARKERS = (
    "kommentar", "analyse", "meinung", "gastkommentar", "rückblick", "rueckblick", "porträt", "portraet",
    "was sie wissen müssen", "was sie wissen muessen", "erklärt", "erklaert", "interview",
)


def _parse_date(value: Any) -> str | None:
    text = str(value or "").strip()
    if not text:
        return None
    text = text.replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(text)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=ZURICH)
        return dt.astimezone(ZURICH).date().isoformat()
    except ValueError:
        match = re.search(r"\b(20\d{2})[-/.](\d{1,2})[-/.](\d{1,2})\b", text)
        if match:
            return f"{match.group(1)}-{int(match.group(2)):02d}-{int(match.group(3)):02d}"
    return None


def _request_html(url: str) -> str:
    headers = {
        "User-Agent": USER_AGENT,
        "Accept-Language": "de-CH,de;q=0.9,en;q=0.7",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    }
    if urlparse(url).netloc.endswith("nzz.ch"):
        cookie = os.getenv("NZZ_COOKIE_HEADER", "").strip()
        if cookie:
            headers["Cookie"] = cookie
    req = urllib.request.Request(url, headers=headers)
    context = ssl.create_default_context()
    with urllib.request.urlopen(req, timeout=15, context=context) as response:
        raw = response.read(1_500_000)
    return raw.decode("utf-8", errors="replace")


def _extract_dates(url: str) -> dict[str, str | None]:
    if is_federal_notice(url):
        detail = fetch_federal_notice(url, _request)
        if detail:
            return {"published_date": detail["published_date"], "updated_date": None}
    try:
        html = _request_html(url)
    except Exception:
        return {"published_date": None, "updated_date": None}

    published = None
    updated = None
    for pattern in DATE_PATTERNS:
        match = pattern.search(html)
        if match:
            published = _parse_date(match.group(1))
            if published:
                break
    for pattern in UPDATE_PATTERNS:
        match = pattern.search(html)
        if match:
            updated = _parse_date(match.group(1))
            if updated:
                break
    if is_federal_notice(url):
        detail = parse_federal_notice(html)
        if detail:
            published = published or detail["published_date"]
    return {"published_date": published, "updated_date": updated}


def _is_epaper(item: dict[str, Any], report_date: str) -> bool:
    source = item.get("source") or {}
    role = str(source.get("role") or "")
    url = str(source.get("url") or "")
    return ("early_epaper" in role or "epaper.nzz.ch" in url) and str(item.get("date") or report_date) == report_date


def _url(item: dict[str, Any]) -> str:
    source = item.get("source") or {}
    return str(source.get("url") or "").strip()


def _key(item: dict[str, Any]) -> str:
    return str(item.get("event_id") or "") or _url(item) or str(item.get("headline") or "")


def _dedupe(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in items:
        key = _key(item)
        if key in seen:
            continue
        seen.add(key)
        out.append(item)
    return out


def _fresh(item: dict[str, Any], report_date: str) -> bool:
    if _is_epaper(item, report_date):
        item["published_date"] = report_date
        item["freshness_basis"] = "epaper_today"
        return True

    published = _parse_date(item.get("published_date") or item.get("published_at"))
    updated = _parse_date(item.get("updated_date") or item.get("updated_at"))
    if published == report_date:
        item["published_date"] = published
        item["updated_date"] = updated
        item["freshness_basis"] = "published_today"
        return True

    status = str(item.get("status") or "")
    if updated == report_date and status in {"Update", "Korrektur"}:
        item["published_date"] = published
        item["updated_date"] = updated
        item["freshness_basis"] = "material_update_today"
        return True

    item["published_date"] = published
    item["updated_date"] = updated
    item["freshness_basis"] = "excluded_old_or_unknown"
    return False


def _text(item: dict[str, Any]) -> str:
    detail = item.get("article_detail") if isinstance(item.get("article_detail"), dict) else {}
    parts = [
        item.get("headline"), item.get("summary"), item.get("why_important"), item.get("post_approach"),
        " ".join(str(v) for v in (item.get("relevance_factors") or [])),
        detail.get("summary"), " ".join(str(v) for v in (detail.get("topics") or [])),
        " ".join(str(v) for v in (detail.get("figures") or [])),
    ]
    return " ".join(str(v or "") for v in parts).casefold()


def _source_text(item: dict[str, Any]) -> str:
    """Use original headline and source metadata, not generated relevance labels."""
    sources = [src for src in [item.get("source"), *(item.get("sources") or [])] if isinstance(src, dict)]
    return " ".join(
        [str(item.get("headline") or "")]
        + [str(src.get(field) or "") for src in sources for field in ("title", "subtitle", "official_context")]
        + ([str(item.get("summary") or "")] if not sources else [])
    ).casefold()


def swiss_eu_treaty_context(item: dict[str, Any]) -> bool:
    """Explicit Swiss-EU treaty coverage, including ordinary EU-Verträge wording."""
    text = _source_text(item)
    treaty = re.search(r"\beu[-– ](?:vertr(?:ag|äg|aeg)\w*|abkommen\w*)\b", text)
    swiss_anchor = re.search(r"\bschweiz\w*\b", text)
    source = item.get("source") or {}
    domestic_parliament = source.get("id") in {
        "ch-parlament", "ch-bund-news", "nzz-schweiz", "srf-schweiz", "watson-schweiz",
    } and re.search(r"\b(?:nationalrat|ständerat|staenderat)\b", text)
    return bool(treaty and (swiss_anchor or domestic_parliament))


def _parliamentary_treaty_outcome(item: dict[str, Any]) -> bool:
    """Recognise reported parliamentary outcomes rather than mere debate previews."""
    if not swiss_eu_treaty_context(item):
        return False
    if item.get("status") not in {"Neu", "Update", "Korrektur"}:
        return False
    if item.get("freshness_basis") not in {"published_today", "material_update_today", "epaper_today"}:
        return False
    text = _source_text(item)
    if not re.search(r"\b(?:nationalrat|ständerat|staenderat|parlament)\b", text):
        return False
    return bool(re.search(
        r"\b(?:setzt sich[^.!?]{0,100}\bdurch|unterliegt (?:bei|in) (?:den|der) abstimmungen?"
        r"|(?:antrag|vorlage|abkommen|vertrag)\w*[^.!?]{0,70}\b(?:angenommen|abgelehnt|verworfen))\b",
        text,
    ))


def _relevance_score(item: dict[str, Any]) -> tuple[int, list[str]]:
    text = _text(item)
    core_hits = sorted(term for term in CORE_RELEVANCE_TERMS if term in text)
    # EU/EWR legal adoption is a specifically relevant CH–EU institutional
    # mechanism when the article explicitly ties it to Switzerland. Previously
    # such coverage fell through to 'generic-only' merely because the article
    # said 'dynamische Rechtsübernahme' rather than 'Vertragspaket'.
    # Require a source-backed Swiss anchor. Generated context strings such as
    # "Schweiz-Relevanz" and generic post suggestions are not evidence that an
    # otherwise foreign EWR article actually concerns Switzerland.
    source_text = _source_text(item)
    if swiss_eu_treaty_context(item):
        core_hits.append("eu-vertraege-schweiz")
    if (re.search(r"\bschweiz\w*\b", source_text) and re.search(r"\beu\b", source_text)
        and re.search(r"\b(?:mra|bilaterale iii|marktzugang|eu-markt|konformitätsbewertung\w*)\b", source_text)):
        core_hits.append("schweiz-eu-marktzugang")
    if ("rechtsübernahme" in source_text or "rechtsuebernahme" in source_text) and any(
        marker in source_text for marker in ("schweiz", "schweizer", "bilateral")
    ):
        core_hits.append("rechtsübernahme-schweiz-eu")
    medium_hits = sorted(term for term in MEDIUM_RELEVANCE_TERMS if term in text)
    weak_hits = sorted(term for term in WEAK_ONLY_TERMS if term in text)
    risk_dossiers = [str(v) for v in (item.get("risk_dossiers") or []) if str(v)]

    score = 0
    reasons: list[str] = []
    if core_hits:
        score += 6
        score += min(3, len(core_hits) - 1)
        reasons.append("core-topic:" + ",".join(core_hits[:3]))
    if medium_hits:
        score += min(3, len(medium_hits))
        reasons.append("supporting-topic:" + ",".join(medium_hits[:3]))
    if risk_dossiers:
        score += 2
        reasons.append("risk-dossier:" + ",".join(risk_dossiers[:2]))

    source = item.get("source") or {}
    source_class = str(source.get("class") or "")
    if source_class == "A" and (core_hits or risk_dossiers):
        score += 1
        reasons.append("primary-source")

    if not core_hits and not risk_dossiers:
        if medium_hits:
            score = min(score, 5)
        elif weak_hits:
            score = min(max(score, 2), 3)
            reasons.append("generic-only")
        else:
            score = 1
            reasons.append("no-core-relevance")

    if not core_hits and not risk_dossiers and "schweiz" not in text:
        score = min(score, 3)
        reasons.append("no-swiss-core-anchor")

    core, verified = core_event(item)
    if core:
        score = max(score, 9 if verified else 8)
        reasons.append("strategy-v1.2:" + core)
    return max(0, min(10, score)), reasons


def _novelty_score(item: dict[str, Any]) -> tuple[int, list[str]]:
    text = _text(item)
    detail = item.get("article_detail") if isinstance(item.get("article_detail"), dict) else {}
    figures = [str(v) for v in (detail.get("figures") or []) if str(v).strip()]
    status = str(item.get("status") or "")
    source_count = len(item.get("sources") or [])

    score = 3
    reasons: list[str] = []

    action_hits = [term for term in NOVELTY_ACTION_TERMS if term in text]
    parliamentary_outcome = _parliamentary_treaty_outcome(item)
    timeline = any(src.get("parliament_detail_status") == "verified" and src.get("parliament_timeline")
                   for src in [item.get("source"), *(item.get("sources") or [])] if isinstance(src, dict))
    if timeline and status in {"Neu", "Update", "Korrektur"}:
        action_hits.append("swiss-eu-parliamentary-timeline")
    source_text = _source_text(item)
    if (re.search(r"\bschweiz\w*\b", source_text) and re.search(r"\beu\b", source_text)
        and re.search(r"\b(?:mra|marktzugang|eu-markt|konformitätsbewertung\w*)\b", source_text)
        and re.search(r"\b(?:geeinigt|aktualisiert|beschlossen|vereinbart|einigt sich|tritt in kraft)\b", source_text)):
        action_hits.append("schweiz-eu-marktzugang")
    if action_hits or parliamentary_outcome:
        score += 3
        if action_hits:
            reasons.append("new-action:" + ",".join(action_hits[:2]))
        if parliamentary_outcome:
            reasons.append("new-action:swiss-eu-parliamentary-outcome")

    # A quantified legal claim (e.g. 800 EU laws per year) is a concrete
    # source fact, not an unspecific EU mention. Baseline identity and date
    # filtering still prevent republishing an unchanged old article.
    if figures or re.search(r"\b\d+(?:[.,]\d+)?\s*(?:mrd|milliard|mio|million|franken|prozent|%|stellen|tage|jahre|gesetze|rechtsakte|verordnungen)\b", text):
        score += 2
        reasons.append("new-figure")

    if item.get("freshness_basis") == "material_update_today":
        score += 2
        reasons.append("material-update-today")
    elif item.get("freshness_basis") in {"published_today", "epaper_today"}:
        score += 1
        reasons.append("published-today")

    if source_count >= 2:
        score += 1
        reasons.append("multi-source")

    if status == "Korrektur":
        score += 1
        reasons.append("correction")

    if any(marker in text for marker in LOW_NOVELTY_MARKERS) and not action_hits and not parliamentary_outcome and not figures:
        score -= 2
        reasons.append("analysis-without-new-fact")

    if status == "Duplikat" and not action_hits and not figures and item.get("freshness_basis") != "material_update_today":
        score -= 1
        reasons.append("seen-before-no-new-signal")

    core, verified = core_event(item)
    if core and item.get("freshness_basis") in {"published_today", "material_update_today", "epaper_today", "authority_catchup"}:
        score = max(score, 7 if verified else 6)
        reasons.append("source-backed-new-development:" + core)
    return max(0, min(10, score)), reasons


def _quality(item: dict[str, Any]) -> dict[str, Any]:
    relevance, relevance_reasons = _relevance_score(item)
    novelty, novelty_reasons = _novelty_score(item)
    quality = round(relevance * 0.6 + novelty * 0.4, 1)

    item["relevance_score"] = relevance
    item["novelty_score"] = novelty
    item["quality_score"] = quality
    item["quality_reasons"] = relevance_reasons + novelty_reasons
    core, verified = core_event(item)
    item["editorial_core"] = core
    item["verified_core"] = verified
    item["quality_qualified"] = relevance >= 6 and novelty >= 5 and quality >= 5.8
    return item


def _rank(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return sorted(
        items,
        key=lambda item: (
            float(item.get("quality_score") or 0),
            int(item.get("novelty_score") or 0),
            int(item.get("relevance_score") or 0),
            int(item.get("post_potential") or 0),
        ),
        reverse=True,
    )


def _pending_key(item: dict) -> str:
    url = _url(item)
    return canonical_url(url) if is_federal_notice(url) or is_parliament_news(url) or core_event(item)[1] else ""


def _load_pending() -> dict:
    if not PENDING_PATH.exists():
        return {}
    return json.loads(PENDING_PATH.read_text(encoding="utf-8")).get("entries", {})


def _write_pending(entries: dict) -> None:
    PENDING_PATH.parent.mkdir(parents=True, exist_ok=True)
    temp = PENDING_PATH.with_suffix(".tmp")
    temp.write_text(json.dumps({"schema_version": 1, "entries": entries}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temp.replace(PENDING_PATH)


def _retry_candidates(entries: dict, current_urls: set[str], report_date: str) -> list[dict]:
    return [entry["item"] for key, entry in entries.items()
            if key not in current_urls and (entry.get("status") in {"pending_date", "pending_detail", "verified_not_selected"}
                or (entry.get("status") == "recovered_historical" and core_event(entry["item"])[1]
                    and str(entry["item"].get("published_date") or entry["item"].get("published_at") or "")[:10] >= (date.fromisoformat(report_date)-timedelta(days=3)).isoformat()))
            and entry.get("first_seen", "") >= (date.fromisoformat(report_date)-timedelta(days=30)).isoformat()]


def _record_pending(entries: dict, items: list[dict], selected_ids: set[str], report_date: str) -> dict:
    for item in items:
        key = _pending_key(item)
        if not key:
            continue
        prior = entries.get(key)
        published = _parse_date(item.get("published_date") or item.get("published_at"))
        # Only unverified relevant public candidates and previously queued records.
        parliament = is_parliament_news(_url(item))
        detail_verified = (item.get("source") or {}).get("parliament_detail_status") == "verified"
        if not prior and (_relevance_score(item)[0] < 6 or
                          (published and published != report_date and not parliament)):
            continue
        # Historical candidates are review records, not current news. Do not
        # keep the whole historical feed indefinitely.
        if not prior and published and published < (date.fromisoformat(report_date)-timedelta(days=30)).isoformat():
            continue
        if prior and prior.get("status") in {"published", "recovered_historical"}:
            continue
        status = ("published" if _key(item) in selected_ids else
                  "pending_detail" if parliament and not detail_verified else
                  "pending_date" if not published else
                  "recovered_historical" if published < report_date else
                  "verified_not_selected")
        entries[key] = {"first_seen": (prior or {}).get("first_seen", report_date),
                        "last_checked": report_date, "status": status, "item": item}
    return {k:v for k,v in entries.items()
            if v.get("first_seen","") >= (date.fromisoformat(report_date)-timedelta(days=30)).isoformat()}


def main() -> int:
    report_date = datetime.now(ZURICH).date().isoformat()
    report_path = REPORT_DIR / f"{report_date}.json"
    if not report_path.is_file():
        raise SystemExit(f"Report not found: {report_path}")

    report = json.loads(report_path.read_text(encoding="utf-8"))
    original_news = report.get("news") or []
    original_candidates = report.get("news_candidates") or []
    original_pool = report.get("news_candidate_pool") or []
    pending = _load_pending()
    current_urls = {_pending_key(i) for i in [*original_news, *original_candidates, *original_pool] if isinstance(i, dict)}
    original_pool = [*original_pool, *_retry_candidates(pending, current_urls, report_date)]

    pools = [original_news, original_candidates, original_pool]
    all_items = _dedupe([item for pool in pools for item in pool if isinstance(item, dict)])

    # Retry an incomplete linked parliamentary article even when its RSS date
    # was known. Copy only the structured, source-backed timetable and date
    # into the public-safe event view, never the SDA article body.
    for item in all_items:
        key = _pending_key(item)
        if not is_parliament_news(_url(item)) or pending.get(key, {}).get("status") != "pending_detail":
            continue
        if (item.get("source") or {}).get("parliament_detail_status") == "verified":
            continue
        detail = fetch_parliament_news(_url(item), _request)
        if not detail:
            continue
        item["published_at"] = detail["published_at"]
        item["published_date"] = _parse_date(detail["published_at"])
        for src in [item.get("source"), *(item.get("sources") or [])]:
            if isinstance(src, dict) and canonical_url(str(src.get("url") or "")) == key:
                src["parliament_detail_status"] = "verified"
                src["parliament_timeline"] = detail["parliament_timeline"]
                src["published_at"] = detail["published_at"]
        timing = timeline_summary(detail["parliament_timeline"])
        if timing:
            item["summary"] = timing

    # Structured RSS/API dates, added by enrich_structured_dates.py, always win.
    # Only items without any usable structured date fall back to article-page metadata.
    fallback_items = [
        item for item in all_items
        if not _is_epaper(item, report_date)
        and not _parse_date(item.get("published_date") or item.get("published_at"))
        and _url(item)
    ]
    urls = sorted({_url(item) for item in fallback_items})
    dates_by_url: dict[str, dict[str, str | None]] = {}
    with ThreadPoolExecutor(max_workers=12) as executor:
        futures = {executor.submit(_extract_dates, url): url for url in urls}
        for future in as_completed(futures):
            url = futures[future]
            try:
                dates_by_url[url] = future.result()
            except Exception:
                dates_by_url[url] = {"published_date": None, "updated_date": None}

    for item in fallback_items:
        info = dates_by_url.get(_url(item)) or {}
        if info.get("published_date") and not _parse_date(item.get("published_date")):
            item["published_date"] = info["published_date"]
            item["date_source"] = "article_metadata_fallback"
        if info.get("updated_date") and not _parse_date(item.get("updated_date")):
            item["updated_date"] = info["updated_date"]
            item.setdefault("date_source", "article_metadata_fallback")

    by_key = {_key(item): item for item in all_items}

    def refresh(pool: list[dict[str, Any]]) -> list[dict[str, Any]]:
        result = []
        for original in pool:
            if not isinstance(original, dict):
                continue
            item = by_key.get(_key(original), original)
            if _fresh(item, report_date):
                result.append(_quality(item))
        return _dedupe(result)

    # Previously missed verified core notices are presented separately; never
    # pretend their original publication date was today or change the delta.
    catchup = []
    cutoff = (date.fromisoformat(report_date) - timedelta(days=3)).isoformat()
    for item in all_items:
        published = _parse_date(item.get("published_date") or item.get("published_at"))
        if published and cutoff <= published < report_date and core_event(item)[1]:
            key = _pending_key(item)
            if key and pending.get(key, {}).get("status") == "published":
                continue
            candidate = dict(item, freshness_basis="authority_catchup", published_date=published)
            candidate = _quality(candidate)
            if candidate["quality_qualified"]:
                catchup.append(candidate)

    fresh_delta = refresh(original_news)
    fresh_candidates = refresh(original_candidates)
    fresh_pool = refresh(original_pool)

    qualified = _rank(_dedupe([*fresh_candidates, *fresh_pool]))
    public_today = [item for item in qualified if item.get("quality_qualified")][:10]
    selected_ids = {_key(item) for item in public_today}

    for item in fresh_pool:
        item["selected"] = _key(item) in selected_ids
    for item in public_today:
        item["selected"] = True

    pending = _record_pending(pending, all_items, set(), report_date)
    if pending or PENDING_PATH.exists():
        _write_pending(pending)
    report["news_catchup"] = _rank(_dedupe(catchup))
    report["news_delta"] = _rank(fresh_delta)
    report["news"] = public_today
    report["news_candidates"] = public_today
    report["news_candidate_pool"] = _rank(fresh_pool)
    report["freshness_policy"] = {
        "timezone": "Europe/Zurich",
        "rule": "published_today_or_material_update_today",
        "unknown_dates_visible": False,
        "report_date": report_date,
        "public_list_semantics": "fresh_today_and_quality_qualified",
        "structured_dates_preferred": True,
        "html_date_fallback_items": len(fallback_items),
        "fresh_delta_count": len(fresh_delta),
        "fresh_pool_count": len(fresh_pool),
        "public_news_count": len(public_today),
        "filtered_candidates": len(original_candidates) - len(fresh_candidates),
        # Review counts, not confirmed missed publications: historical entries
        # never enter the public current-news list.
        "historical_review_count": sum(e.get("status") == "recovered_historical" for e in pending.values()),
        "pending_parliament_detail_count": sum(e.get("status") == "pending_detail" for e in pending.values()),
    }
    report["quality_policy"] = {
        "max_items": 10,
        "fill_target": False,
        "relevance_min": 6,
        "novelty_min": 5,
        "quality_min": 5.8,
        "quality_formula": "0.6*relevance + 0.4*novelty",
        "qualified_count": len(public_today),
    }

    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(
        f"Freshness+quality filter: delta={len(fresh_delta)}; pool={len(fresh_pool)}; "
        f"qualified={len(public_today)}; fallback_dates={len(fallback_items)}; date={report_date}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


