from __future__ import annotations

import json
import os
import re
from pathlib import Path
from urllib.parse import urlparse
from datetime import datetime
from zoneinfo import ZoneInfo

from editorial_core import core_event
from gmail_trace import finalise_gmail_trace
from filter_report_freshness import swiss_eu_treaty_context, _load_pending, _write_pending, _pending_key
from url_identity import article_identity, is_nzz_epaper_source
from selection_trace import finalise_selection_trace

REPORT_DIR = Path("data/monitor/reports")
ZURICH = ZoneInfo("Europe/Zurich")

SWISS_DOMESTIC_SOURCE_IDS = {
    "ch-bund-news", "ch-bk", "ch-parlament", "ch-fedlex", "ch-seco", "ch-sem",
    "ch-bfe", "ch-astra", "ch-bfs", "ch-bsv", "ch-efd", "ch-finma", "ch-snb", "ch-vbs",
    "ch-armasuisse", "ch-efk", "nzz-schweiz", "srf-schweiz", "watson-schweiz",
}

PRIMARY_SOURCE_IDS = {
    "ch-bund-news", "ch-bk", "ch-parlament", "ch-fedlex", "ch-seco", "ch-sem",
    "ch-bfe", "ch-astra", "ch-bfs", "ch-bsv", "ch-efd", "ch-finma", "ch-snb", "ch-vbs",
    "ch-armasuisse", "ch-efk",
}

STRATEGIC_SWISS_TOPICS = (
    "stromabkommen", "personenfreiz", "eu-paket", "vertragspaket", "integrationsvertrag",
    "ahv", "mehrwertsteuer", "mwst", "ubs", "finma", "snb", "f-35", "f35", "patriot",
    "migration", "zuwanderung", "asyl", "souveraen", "souverän", "bundeshaushalt",
    "staatsfinanzen", "versorgungssicherheit", "air2030", "bodluv", "bankenregulierung",
    "steuererhöhung", "steuererhoehung", "staatsausgaben", "postfinance", "srg", "medienabgabe",
)

DIRECT_DEMOCRACY_TERMS = (
    "abstimmung", "volksinitiative", "referendum", "volksentscheid", "ständemehr", "staendemehr",
)

FOREIGN_PATH_MARKERS = ("/international/", "/usa/", "/ausland/", "/world/", "/international")
COMPARISON_MARKERS = (
    "ähnlich wie in der schweiz", "aehnlich wie in der schweiz", "orientiert sich an der schweiz",
    "schweiz als vorbild", "vergleichbar mit dem nationalrat", "vergleichbar mit dem ständerat",
    "vergleichbar mit dem staenderat",
)

STORY_ANCHORS = (
    "snb", "ubs", "finma", "ahv", "f-35", "f35", "patriot", "air2030", "bodluv",
    "stromabkommen", "eu-paket", "vertragspaket", "migration", "asyl", "personenfreizügigkeit",
    "personenfreizuegigkeit", "mehrwertsteuer", "mwst", "postfinance", "srg",
)

DIGEST_MARKERS = (
    "das wichtigste des tages", "das wichtigste vom tag", "ticker", "live-ticker", "liveticker",
    "meldungen wirtschaft", "die neuesten meldungen", "news des tages", "überblick", "ueberblick",
)

STOPWORDS = {
    "der", "die", "das", "den", "dem", "des", "ein", "eine", "einer", "eines", "einem", "einen",
    "und", "oder", "mit", "für", "fuer", "von", "vom", "im", "in", "am", "an", "auf", "zu", "zur",
    "zum", "nach", "vor", "bei", "aus", "ist", "sind", "wird", "werden", "hat", "haben", "so", "wie",
    "mehr", "neue", "neuen", "neueste", "meldungen", "wirtschaft", "schweiz", "schweizer", "franken",
}


def _text(item: dict) -> str:
    detail = item.get("article_detail") if isinstance(item.get("article_detail"), dict) else {}
    return " ".join(
        str(v or "") for v in (
            item.get("headline"), item.get("summary"), item.get("why_important"),
            item.get("post_approach"), detail.get("summary"),
        )
    ).casefold()


def _source(item: dict) -> dict:
    return item.get("source") if isinstance(item.get("source"), dict) else {}


def _is_foreign_context(item: dict, text: str) -> bool:
    source = _source(item)
    sid = str(source.get("id") or "")
    url = str(source.get("url") or "")
    path = urlparse(url).path.casefold()
    if sid in SWISS_DOMESTIC_SOURCE_IDS:
        return False
    if any(marker in path for marker in FOREIGN_PATH_MARKERS):
        return True
    return any(marker in text for marker in COMPARISON_MARKERS)


def _replace_label(value: str) -> str:
    text = value or ""
    low = text.casefold()
    if "milliardenbelastung" in low and any(marker in low for marker in ("gewinn", "gewinn von", "ausschüttung", "ausschuettung")):
        return re.sub(r"Milliardenbelastung", "Milliardenbetrag", text, flags=re.IGNORECASE)
    return text


def _fix_context_labels(item: dict) -> None:
    item["why_important"] = _replace_label(str(item.get("why_important") or ""))
    item["post_approach"] = _replace_label(str(item.get("post_approach") or ""))
    detail = item.get("article_detail") if isinstance(item.get("article_detail"), dict) else None
    if detail:
        detail["relevance"] = _replace_label(str(detail.get("relevance") or ""))
        topics = detail.get("topics") or []
        detail["topics"] = [_replace_label(str(v)) for v in topics]
    factors = item.get("relevance_factors") or []
    item["relevance_factors"] = [_replace_label(str(v)) for v in factors]


def _apply(item: dict) -> dict:
    _fix_context_labels(item)
    text = _text(item)
    reasons = list(item.get("quality_reasons") or [])
    relevance = int(item.get("relevance_score") or 0)
    novelty = int(item.get("novelty_score") or 0)

    if "wahlbarometer" in text and any(str(r).startswith("core-topic:srg") for r in reasons):
        relevance = min(relevance, 5)
        reasons.append("guard:srg-wahlbarometer-not-service-public")

    strategic = any(term in text for term in STRATEGIC_SWISS_TOPICS) or swiss_eu_treaty_context(item) or bool(core_event(item)[0])
    direct_democracy = any(term in text for term in DIRECT_DEMOCRACY_TERMS)

    # Sports bids can pick up generic Swiss political/financial score labels.
    # Only permit an Olympic item when the actual headline or source text
    # establishes a concrete connection to the monitor's strategic dossiers.
    source = _source(item)
    original_text = " ".join(str(v or "") for v in (
        item.get("headline"), source.get("title"), source.get("subtitle"),
    )).casefold()
    headline = str(item.get("headline") or "").casefold()
    olympic = bool(re.search(r"\bolymp(?:ia|isch|ic)\w*|\bioc\b", headline))
    direct_core = any(term in original_text for term in STRATEGIC_SWISS_TOPICS)
    if olympic and not direct_core:
        relevance = min(relevance, 4)
        reasons.append("guard:olympics-without-strategic-topic")

    if direct_democracy and not strategic:
        relevance = min(relevance, 4)
        reasons.append("guard:direct-democracy-without-strategic-topic")

    foreign = _is_foreign_context(item, text)
    if foreign and not strategic:
        relevance = min(relevance, 4)
        reasons.append("guard:foreign-context-without-swiss-core-impact")

    generic_foreign = foreign and any(term in text for term in ("abstimmung", "parlament", "nationalrat", "ständerat", "staenderat"))
    if generic_foreign and not strategic:
        relevance = min(relevance, 3)
        reasons.append("guard:foreign-democracy-terms-only")

    quality = round(relevance * 0.6 + novelty * 0.4, 1)
    item["relevance_score"] = relevance
    item["quality_score"] = quality
    item["quality_reasons"] = reasons
    item["quality_qualified"] = relevance >= 6 and novelty >= 5 and quality >= 5.8
    return item


def _tokens(item: dict) -> set[str]:
    text = " ".join((str(item.get("headline") or ""), str(item.get("summary") or ""))).casefold()
    words = re.findall(r"[a-zäöü0-9][a-zäöü0-9-]{2,}", text)
    return {w for w in words if w not in STOPWORDS and not w.isdigit()}


def _numbers(item: dict) -> set[str]:
    text = " ".join((str(item.get("headline") or ""), str(item.get("summary") or ""))).casefold()
    nums = set()
    for raw in re.findall(r"\b\d+(?:[.,]\d+)?\b", text):
        nums.add(raw.replace(",", "."))
    return nums


def _anchors(item: dict) -> set[str]:
    text = _text(item)
    return {anchor for anchor in STORY_ANCHORS if anchor in text}


def _paper_keys(item: dict) -> set[str]:
    sources = [item.get("source"), *(item.get("sources") or [])]
    return {
        key
        for source in sources
        if isinstance(source, dict) and is_nzz_epaper_source(source)
        if (key := article_identity(source))
    }


def _same_story(a: dict, b: dict) -> bool:
    a_paper, b_paper = _paper_keys(a), _paper_keys(b)
    if a_paper and b_paper:
        return bool(a_paper & b_paper)
    ta, tb = _tokens(a), _tokens(b)
    if not ta or not tb:
        return False
    overlap = len(ta & tb) / max(1, len(ta | tb))
    if overlap >= 0.55:
        return True

    aa, ab = _anchors(a), _anchors(b)
    na, nb = _numbers(a), _numbers(b)
    if aa & ab and na & nb and overlap >= 0.18:
        return True
    return False


def _is_primary_source(src: dict) -> bool:
    if src.get("source_type") == "medienbericht":
        return False
    return str(src.get("id") or "") in PRIMARY_SOURCE_IDS or str(src.get("class") or "") == "A"


def _source_rank(src: dict) -> tuple[int, int]:
    priority_rank = {"P1": 0, "P2": 1, "M1": 2, "M2": 3}
    return (
        0 if _is_primary_source(src) else 1,
        priority_rank.get(str(src.get("priority") or ""), 9),
    )


def _promote_primary_source(item: dict) -> None:
    sources = [src for src in (item.get("sources") or []) if isinstance(src, dict)]
    if not sources:
        return
    best = min(sources, key=_source_rank)
    if not _is_primary_source(best):
        return

    item["source"] = dict(best)
    item["source_display"] = str(best.get("name") or item.get("source_display") or "")
    if best.get("title"):
        item["headline"] = str(best.get("title"))
    if best.get("subtitle") and not any(src.get("parliament_timeline") for src in sources):
        item["summary"] = str(best.get("subtitle"))
        detail = item.get("article_detail") if isinstance(item.get("article_detail"), dict) else None
        if detail:
            detail["summary"] = str(best.get("subtitle"))
    reasons = list(item.get("quality_reasons") or [])
    if "guard:primary-source-promoted" not in reasons:
        reasons.append("guard:primary-source-promoted")
    item["quality_reasons"] = reasons


def _merge_sources(target: dict, other: dict) -> None:
    combined = []
    seen = set()
    for src in list(target.get("sources") or []) + list(other.get("sources") or []):
        if not isinstance(src, dict):
            continue
        key = article_identity(src) if is_nzz_epaper_source(src) else str(src.get("url") or "")
        key = key or f"{src.get('id')}|{src.get('title')}"
        if key in seen:
            continue
        seen.add(key)
        combined.append(src)
    target["sources"] = combined
    target["source_count"] = len(combined)
    merged_ids = [str(v) for v in (target.get("merged_event_ids") or []) if str(v)]
    for event_id in (target.get("event_id"), other.get("event_id")):
        event_id = str(event_id or "")
        if event_id and event_id not in merged_ids:
            merged_ids.append(event_id)
    target["merged_event_ids"] = merged_ids
    reasons = list(target.get("quality_reasons") or [])
    if "guard:semantic-duplicate-cluster" not in reasons:
        reasons.append("guard:semantic-duplicate-cluster")
    target["quality_reasons"] = reasons
    _promote_primary_source(target)


def _cluster(items: list[dict]) -> list[dict]:
    ordered = _rank_quality(items)
    clusters: list[dict] = []
    for item in ordered:
        match = next((existing for existing in clusters if _same_story(existing, item)), None)
        if match is None:
            _promote_primary_source(item)
            clusters.append(item)
            continue
        _merge_sources(match, item)
    return clusters


def _is_digest(item: dict) -> bool:
    headline = str(item.get("headline") or "").casefold()
    return any(marker in headline for marker in DIGEST_MARKERS)


def _digest_repeats_existing_story(digest: dict, others: list[dict]) -> bool:
    digest_anchors = _anchors(digest)
    digest_numbers = _numbers(digest)
    if not digest_anchors:
        return False
    for other in others:
        if other is digest or _is_digest(other):
            continue
        if not (_anchors(other) & digest_anchors):
            continue
        shared_numbers = _numbers(other) & digest_numbers
        if shared_numbers or _same_story(digest, other):
            return True
    return False


def _suppress_redundant_digests(items: list[dict]) -> list[dict]:
    out: list[dict] = []
    for item in items:
        if _is_digest(item) and _digest_repeats_existing_story(item, items):
            item["quality_qualified"] = False
            reasons = list(item.get("quality_reasons") or [])
            if "guard:redundant-digest" not in reasons:
                reasons.append("guard:redundant-digest")
            item["quality_reasons"] = reasons
        out.append(item)
    return out


def _rank_quality(items: list[dict]) -> list[dict]:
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


def _rank(items: list[dict]) -> list[dict]:
    return sorted(
        items,
        key=lambda item: (
            bool(item.get("verified_core")),
            bool(item.get("editorial_core")),
            int(item.get("post_potential") or 0),
            float(item.get("quality_score") or 0),
            int(item.get("novelty_score") or 0),
            int(item.get("relevance_score") or 0),
        ),
        reverse=True,
    )


def main() -> int:
    report_date = datetime.now(ZURICH).date().isoformat()
    path = REPORT_DIR / f"{report_date}.json"
    if not path.is_file():
        raise SystemExit(f"Report not found: {path}")

    report = json.loads(path.read_text(encoding="utf-8"))
    # Keep stage counters: a successful fetch and even a positive freshness
    # result may otherwise end as an unexplained empty public news list.
    original_pool = [item for item in (report.get("news_candidate_pool") or []) if isinstance(item, dict)]
    qualified_before_guard = sum(item.get("quality_qualified") is True for item in original_pool)
    guarded_pool = [_apply(dict(item)) for item in original_pool]
    qualified_after_context = sum(item.get("quality_qualified") is True for item in guarded_pool)
    pool = _cluster(guarded_pool)
    pool = _suppress_redundant_digests(pool)
    pool = _rank(pool)
    news = [item for item in pool if item.get("quality_qualified")][:10]
    selected = {str(item.get("event_id") or "") for item in news}
    for item in pool:
        item["selected"] = str(item.get("event_id") or "") in selected
    for item in news:
        item["selected"] = True

    # Apply the same contextual safeguards to delayed official items, but keep
    # them out of the new/current list and preserve actual publication dates.
    catchup = _cluster([_apply(dict(i)) for i in report.get("news_catchup", []) if isinstance(i, dict)])
    report["news_catchup"] = [i for i in catchup if i.get("quality_qualified")]
    report["news"] = news
    report["news_candidates"] = news
    report["news_candidate_pool"] = pool
    pending = _load_pending()
    for item in news:
        key = _pending_key(item)
        if key in pending:
            pending[key]["status"] = "published"
    if pending:
        _write_pending(pending)
    qp = report.setdefault("quality_policy", {})
    qp["contextual_guard"] = True
    qp["qualified_count"] = len(news)
    qp["stage_counts"] = {
        "fresh_pool": len(original_pool),
        "qualified_before_context_guard": qualified_before_guard,
        "qualified_after_context_guard": qualified_after_context,
        "qualified_after_clustering_and_digest_guard": sum(item.get("quality_qualified") is True for item in pool),
        "published_candidates": len(news),
    }
    qp["foreign_comparison_is_not_swiss_relevance"] = True
    qp["srg_wahlbarometer_exception"] = True
    qp["generic_direct_democracy_not_core"] = True
    qp["semantic_duplicate_clustering"] = True
    qp["context_label_normalization"] = True
    qp["redundant_digest_suppression"] = True
    qp["primary_source_preference"] = True
    qp["public_sort"] = "verified_core_then_editorial_core_then_post_potential_and_quality"

    raw_path = Path(os.getenv("MONITOR_OUTPUT_DIR", "monitor-out")) / "monitor-daily-run.json"
    if raw_path.is_file():
        try:
            raw = json.loads(raw_path.read_text(encoding="utf-8"))
            discovery = raw.get("news_discovery") or {}
            trace = discovery.get("gmail_trace") or []
            final_counts = finalise_gmail_trace(trace, news, pool)
            discovery.setdefault("gmail_diagnostics", {}).update(final_counts)
            selection_trace = discovery.get("selection_trace") or []
            selection_counts = finalise_selection_trace(selection_trace, news, pool)
            discovery["selection_trace_counts"] = selection_counts
            raw_path.write_text(json.dumps(raw, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            report.setdefault("quality", {}).setdefault("gmail_diagnostics", {}).update(final_counts)
            report.setdefault("quality", {})["selection_trace_counts"] = selection_counts
        except (OSError, ValueError, TypeError) as exc:
            print(f"Gmail trace finalisation warning: {type(exc).__name__}: {exc}")

    path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Contextual quality guard: qualified={len(news)}; clustered={len(pool)}; date={report_date}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

