"""Validate Codex NZZ scouting and convert it to Daily Run candidate events."""

from __future__ import annotations

import hashlib
from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any
from urllib.parse import urlsplit

EPAPER_URL = "https://epaper.nzz.ch/storefront/8"


def _score(candidate: dict[str, Any]) -> Decimal:
    raw = candidate.get("raw_scores")
    if not isinstance(raw, list) or len(raw) != 8 or any(
        type(value) is not int or value < 0 or value > 5 for value in raw
    ):
        raise ValueError("Codex candidate needs eight integer raw_scores from 0 to 5")
    expected = (Decimal(sum(raw)) / 4).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
    try:
        given = Decimal(str(candidate.get("post_potential")))
    except (InvalidOperation, TypeError):
        raise ValueError("Codex candidate has invalid post_potential") from None
    if given != expected or not Decimal("5.0") < given <= Decimal("10.0"):
        raise ValueError(f"Codex score {given} differs from raw score {expected} or is out of range")
    return given


def convert_report(payload: dict[str, Any], report_date: str, edition: str) -> list[dict[str, Any]]:
    """Return validated event objects without rescoring the editorial judgment."""
    if payload.get("origin") != "codex_nzz_scout" or payload.get("schema_version") != 1:
        raise ValueError("Unsupported Codex NZZ handoff")
    if payload.get("date") != report_date or payload.get("edition") != edition:
        raise ValueError("Codex NZZ handoff date or edition does not match its archive path")
    try:
        date.fromisoformat(report_date)
    except ValueError:
        raise ValueError("Invalid Codex NZZ issue date") from None
    candidates = payload.get("post_candidates")
    if not isinstance(candidates, list):
        raise ValueError("Codex NZZ handoff needs post_candidates list")

    events: list[dict[str, Any]] = []
    seen: set[tuple[str, int]] = set()
    for candidate in candidates:
        if not isinstance(candidate, dict):
            raise ValueError("Codex NZZ candidate must be an object")
        title = str(candidate.get("title") or "").strip()
        summary = str(candidate.get("summary") or "").strip()
        section = str(candidate.get("section") or "").strip()
        page = candidate.get("page")
        if not title or not summary or not section or type(page) is not int or page < 1:
            raise ValueError("Codex NZZ candidate needs title, summary, section and printed page")
        potential = _score(candidate)
        if any(key in candidate for key in ("draft_x", "draft_instagram", "post_drafts", "article_text", "pdf")):
            raise ValueError("Unapproved drafts, article text and PDFs must not enter the public handoff")
        if len(title) > 300 or len(summary) > 700:
            raise ValueError("Codex NZZ handoff text is too long")
        page_end = candidate.get("page_end", page)
        if type(page_end) is not int or page_end < page:
            raise ValueError("Codex NZZ page_end must be an integer at least page")
        details = {}
        for field in ("author", "rationale", "political_angle", "risk_note"):
            value = candidate.get(field, "")
            if not isinstance(value, str) or len(value) > 700:
                raise ValueError(f"Invalid Codex NZZ {field}")
            details[field] = value.strip()
        primary_sources = candidate.get("primary_sources", [])
        if not isinstance(primary_sources, list):
            raise ValueError("Codex NZZ primary_sources must be a list")
        clean_sources = []
        for item in primary_sources:
            if not isinstance(item, dict):
                raise ValueError("Invalid Codex NZZ primary source")
            label, url = item.get("title"), item.get("url")
            if not isinstance(label, str) or not isinstance(url, str) or not label.strip() or len(label) > 200:
                raise ValueError("Invalid Codex NZZ primary source title")
            parsed = urlsplit(url)
            if parsed.scheme != "https" or not parsed.netloc or len(url) > 1000:
                raise ValueError("Codex NZZ primary source needs an HTTPS URL")
            clean_sources.append({"title": label.strip(), "url": url})
        key = (title.casefold(), page)
        if key in seen:
            raise ValueError(f"Duplicate Codex NZZ candidate: {title}")
        seen.add(key)
        event_id = "codex-epaper-" + hashlib.sha256(
            f"{report_date}|{edition}|{title}|{page}".encode("utf-8")
        ).hexdigest()[:20]
        source = {
            "source_id": "nzzas-epaper" if edition == "nzzas" else "nzz-epaper",
            "source_name": "NZZ am Sonntag E-Paper" if edition == "nzzas" else "NZZ E-Paper",
            "source_class": "B",
            "priority": "M1",
            "source_role": "early_epaper",
            "source_stage": "Vorab E-Paper",
            "title": title,
            "subtitle": summary,
            "url": f"{EPAPER_URL}#page={page}",
            "page": page,
            "publication_date": report_date,
            "article_facts": {
                "basis": "Vollständige PDF-Lektüre durch Codex; Abschnitt: " + section,
                "figures": [],
                "terms": [],
            },
        }
        events.append({
            "event_id": event_id,
            "title": title,
            "score": int((potential * 2).to_integral_value(rounding=ROUND_HALF_UP)),
            "codex_post_potential": float(potential),
            "codex_summary": summary,
            "codex_section": section,
            "codex_page": page,
            "codex_page_end": page_end,
            "codex_raw_scores": candidate["raw_scores"],
            "codex_primary_sources": clean_sources,
            **{"codex_" + key: value for key, value in details.items()},
            "editorial_origin": "codex_nzz_scout",
            "status": "Neu",
            "source_stage": "Vorab E-Paper",
            "sources": [source],
            "source_count": 1,
            "reasons": [],
        })
    return events
