from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from typing import Any

from config import REPO_ROOT
from storage import write_json

STATE_PATH = REPO_ROOT / "data" / "monitor" / "state" / "risk_state.json"
SCHEMA_VERSION = 4

RISK_TERMS: dict[str, tuple[str, ...]] = {
    "ubs": ("ubs", "too big to fail", "too-big-to-fail", "kapitalanforder", "eigenmittel", "finma", "bankenregul"),
    "f35": ("f-35", "f35", "air2030", "kampfflugzeug", "lockheed martin"),
    "patriot": ("patriot", "bodluv", "bodengestützte luftverteidigung", "luftverteidigung"),
    "ahv13": ("13. ahv", "13 ahv", "13. rente", "13 rente", "ahv-rente", "ahv rente", "ahv2030", "ahv 2030"),
    "pfz": ("personenfreizügigkeit", "personenfreizuegigkeit", "freizügigkeitsabkommen", "unionsbürgerrichtlinie", "personenverkehr", "schutzklausel"),
}

RISK_EVENT_TERMS: dict[str, set[str]] = {
    "ubs": {"ubs", "finma", "snb"},
    "f35": {"f-35", "f35"},
    "patriot": {"patriot"},
    "ahv13": {"ahv", "13. ahv"},
    "pfz": {"personenfreizuegigkeit", "personenfreizügigkeit"},
}

RISK_SOURCE_IDS: dict[str, set[str]] = {
    "ubs": {"ch-bund-news", "ch-efd", "ch-finma", "ch-snb", "ch-parlament", "ch-efk"},
    "f35": {"ch-bund-news", "ch-vbs", "ch-armasuisse", "ch-parlament", "ch-efk"},
    "patriot": {"ch-bund-news", "ch-vbs", "ch-armasuisse", "ch-parlament", "ch-efk"},
    "ahv13": {"ch-bund-news", "ch-bsv", "ch-bk", "ch-parlament", "ch-efd"},
    "pfz": {"ch-parlament", "ch-bund-news"},
}

HEALTHY_SOURCE_STATUSES = {"new_publication", "checked_no_new"}


def _empty_state() -> dict[str, Any]:
    return {"schema_version": SCHEMA_VERSION, "last_run": None, "last_complete_run": None, "risks": {}}


def _load_state() -> dict[str, Any]:
    if not STATE_PATH.is_file():
        return _empty_state()
    try:
        payload = json.loads(STATE_PATH.read_text(encoding="utf-8"))
        if not isinstance(payload, dict):
            return _empty_state()
        payload.setdefault("last_run", None)
        payload.setdefault("last_complete_run", payload.get("last_run"))
        payload.setdefault("risks", {})
        old_version = int(payload.get("schema_version", 0) or 0)
        if old_version < 2:
            for risk in payload["risks"].values():
                if isinstance(risk, dict):
                    seen = list(risk.get("seen_fingerprints", []))
                    risk.setdefault("baseline_seen_fingerprints", seen)
                    risk.setdefault("observed_fingerprints", seen)
        payload["schema_version"] = SCHEMA_VERSION
        return payload
    except Exception:
        return _empty_state()


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text.casefold()).strip()


def _dedup_key(finding: dict[str, Any]) -> str:
    title = _norm(str(finding.get("title") or ""))
    # SDA republications on parliament.ch can have distinct URLs.
    if finding.get("source_id") == "ch-parlament" and title.startswith("sda-meldung"):
        day = str(finding.get("published_at") or finding.get("publication_date") or "")[:10]
        return "sda:" + hashlib.sha256((day + "|" + title).encode()).hexdigest()
    # The same official release is often syndicated on the News Service Bund
    # and department websites. Strip the navigation wrapper, but never fuzzy-
    # match distinct announcements or merge independent media reporting.
    if finding.get("source_id") in {"ch-bund-news", "ch-vbs", "ch-armasuisse", "ch-efd",
                                   "ch-finma", "ch-snb", "ch-efk", "ch-bsv", "ch-bk"}:
        title = re.sub(r"^mehr über\s+[«“\"]?", "", title).strip("«»“”\" ")
        if title:
            return "official-title:" + hashlib.sha256(title.encode()).hexdigest()
    return str(finding.get("fingerprint") or "")


def _finding_terms(finding: dict[str, Any]) -> set[str]:
    terms = {str(v).casefold() for v in finding.get("detected_terms", []) or []}
    title = _norm(str(finding.get("title", "")))
    for risk_terms in RISK_TERMS.values():
        for term in risk_terms:
            if term in title:
                terms.add(term)
    return terms


def _title_matches_risk(risk_id: str, finding: dict[str, Any]) -> bool:
    title = _norm(str(finding.get("title", "")))
    if risk_id == "ahv13":
        return bool(re.search(r"\bahv\b|13\. rente|13 rente|ahv2030", title))
    return any(term in title for term in RISK_TERMS.get(risk_id, ()))


def _context_matches_risk(risk_id: str, finding: dict[str, Any]) -> bool:
    """Allow PDF context terms only where they are reasonably local to an article.

    On e-paper front pages, several unrelated teasers share the same text region, so
    context-only matches there are too noisy. Interior article pages may still use
    detected_terms to link generic headlines such as "Im Jet-Tempo veraltet".
    """
    terms = _finding_terms(finding)
    event_terms = RISK_EVENT_TERMS.get(risk_id, set())
    text_terms = RISK_TERMS.get(risk_id, ())
    context_hit = bool(terms & event_terms or any(term in terms for term in text_terms))
    if not context_hit:
        return False

    if str(finding.get("source_role", "")) == "early_epaper":
        try:
            page = int(finding.get("page", 0) or 0)
        except (TypeError, ValueError):
            page = 0
        return page > 1

    return True


def link_risk_signals(findings: list[dict[str, Any]], risks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    active_ids = {str(r.get("id")) for r in risks if r.get("active", True)}
    signals: list[dict[str, Any]] = []
    for finding in findings:
        for risk_id in active_ids:
            if not (_title_matches_risk(risk_id, finding) or _context_matches_risk(risk_id, finding)):
                continue
            signals.append({
                "risk_id": risk_id,
                "fingerprint": finding.get("fingerprint"),
                "source_id": finding.get("source_id"),
                "source_name": finding.get("source_name"),
                "title": finding.get("title"),
                "url": finding.get("url"),
                "source_role": finding.get("source_role"),
                "status": "Primärquelle prüfen" if finding.get("source_class") != "A" else "Primärquelle",
            })
    return signals


def _matches_primary(risk_id: str, finding: dict[str, Any]) -> bool:
    allowed = RISK_SOURCE_IDS.get(risk_id, set())
    if allowed and str(finding.get("source_id")) not in allowed:
        return False
    title = _norm(str(finding.get("title", "")))
    subtitle = _norm(str(finding.get("subtitle") or ""))
    text = title + " " + subtitle
    if risk_id == "f35" and "radarstandort" in title and not any(t in title for t in ("f-35", "f35", "kampfflugzeug")):
        return False
    if risk_id == "pfz":
        return (any(t in text for t in RISK_TERMS["pfz"])
                and any(t in text for t in ("eu-paket", "schweiz–eu", "schweiz-eu", "bilateralen", "freizügigkeitsabkommen"))
                and any(t in text for t in ("beschloss", "beschliesst", "genehmigt", "lehnte", "entscheid", "verabschiedet", "korrigiert", "stimmt", "differenzbereinigung")))
    return _title_matches_risk(risk_id, {"title": text})


def risk_links_for_event(event: dict[str, Any]) -> list[str]:
    title = _norm(str(event.get("title", "")))
    linked: list[str] = []
    sources = [src for src in event.get("sources", []) if isinstance(src, dict)]
    for risk_id in RISK_EVENT_TERMS:
        title_hit = _title_matches_risk(risk_id, {"title": title})
        context_hit = any(_context_matches_risk(risk_id, src) for src in sources)
        if title_hit or context_hit:
            linked.append(risk_id)
    return linked


def annotate_events_with_risks(events: list[dict[str, Any]]) -> None:
    for event in events:
        linked = risk_links_for_event(event)
        event["risk_dossiers"] = linked
        if linked:
            event["risk_follow_up"] = "Primärquelle prüfen"


def _risk_source_health(risk_id: str, source_runs: list[dict[str, Any]] | None) -> dict[str, Any]:
    required = sorted(RISK_SOURCE_IDS.get(risk_id, set()))
    if source_runs is None:
        return {"complete": True, "required": required, "failed": [], "missing": []}
    by_id = {str(run.get("source_id")): run for run in source_runs}
    missing = [source_id for source_id in required if source_id not in by_id]
    failed = [
        source_id for source_id in required
        if source_id in by_id and str(by_id[source_id].get("status")) not in HEALTHY_SOURCE_STATUSES
    ]
    return {"complete": not missing and not failed, "required": required, "failed": failed, "missing": missing}


def check_risks(
    risks: list[dict[str, Any]],
    findings: list[dict[str, Any]],
    persist: bool,
    advance_baseline: bool = True,
    source_runs: list[dict[str, Any]] | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    state = _load_state()
    stored_risks = state.setdefault("risks", {})
    now = datetime.now(timezone.utc)
    checked_at = now.isoformat()
    report_date = now.date().isoformat()
    results: list[dict[str, Any]] = []

    for risk in risks:
        if not risk.get("active", True):
            continue
        risk_id = str(risk.get("id", ""))
        title = str(risk.get("title", risk_id))
        previous = stored_risks.get(risk_id, {}) if isinstance(stored_risks.get(risk_id, {}), dict) else {}
        baseline_seen = {str(v) for v in previous.get("baseline_seen_fingerprints", previous.get("seen_fingerprints", []))}
        observed = {str(v) for v in previous.get("observed_fingerprints", previous.get("seen_fingerprints", []))}
        matching = [finding for finding in findings if _matches_primary(risk_id, finding)]
        matching = [item for item in matching if item.get("fingerprint")]
        known_keys = set(previous.get("baseline_seen_keys", []))
        known_keys.update(_dedup_key(item) for item in matching if str(item["fingerprint"]) in baseline_seen)
        unique_new = {}
        for item in matching:
            key = _dedup_key(item)
            if str(item["fingerprint"]) not in baseline_seen and key not in known_keys:
                unique_new.setdefault(key, item)
        matching_fps = {str(item.get("fingerprint", "")) for item in matching if item.get("fingerprint")}
        has_baseline = bool(previous.get("baseline_created_at")) or bool(baseline_seen)
        health = _risk_source_health(risk_id, source_runs)

        if not health["complete"]:
            new_items = list(unique_new.values()) if has_baseline else []
            status = "incomplete"
        elif not has_baseline:
            new_items = list(unique_new.values()) if risk_id == "pfz" else []
            status = "changed" if new_items else "baseline"
        else:
            new_items = list(unique_new.values())
            status = "changed" if new_items else "unchanged"

        sources = [{
            "source_id": item.get("source_id"),
            "source_name": item.get("source_name"),
            "title": item.get("title"),
            "url": item.get("url"),
            "fingerprint": item.get("fingerprint"),
            "dedup_key": _dedup_key(item),
        } for item in new_items]

        dossier_can_advance = bool(advance_baseline and health["complete"])
        result = {
            "date": report_date,
            "risk_id": risk_id,
            "topic": title,
            "status": status,
            "news": [str(item.get("title", "")) for item in new_items[:3]],
            "change_recommended": "Ja" if new_items and health["complete"] else "Nein",
            "sources": sources,
            "matched_current_items": len(matching),
            "new_items": len(new_items),
            "source_check_complete": health["complete"],
            "required_p1_sources": health["required"],
            "failed_p1_sources": health["failed"],
            "missing_p1_sources": health["missing"],
            "baseline_advanced": bool(persist and dossier_can_advance),
        }
        results.append(result)

        if persist:
            history = list(previous.get("history", []))
            history.append({
                "checked_at": checked_at,
                "status": status,
                "new_items": len(new_items),
                "sources": sources,
                "source_check_complete": health["complete"],
                "failed_p1_sources": health["failed"],
                "missing_p1_sources": health["missing"],
                "baseline_advanced": bool(dossier_can_advance),
            })
            observed |= matching_fps
            new_baseline = set(baseline_seen)
            baseline_created_at = previous.get("baseline_created_at")
            last_changed = previous.get("last_changed")
            if dossier_can_advance:
                new_baseline |= matching_fps
                baseline_created_at = baseline_created_at or checked_at
                if new_items:
                    last_changed = checked_at
            stored_risks[risk_id] = {
                "risk_id": risk_id,
                "title": title,
                "baseline_created_at": baseline_created_at,
                "last_checked": checked_at,
                "last_changed": last_changed,
                "baseline_seen_fingerprints": sorted(new_baseline),
                "baseline_seen_keys": sorted(known_keys | ({_dedup_key(item) for item in matching} if dossier_can_advance else set())),
                "observed_fingerprints": sorted(observed),
                "seen_fingerprints": sorted(observed),
                "source_check_complete": health["complete"],
                "history": history,
            }

    if persist:
        state["schema_version"] = SCHEMA_VERSION
        all_complete = all(item.get("source_check_complete") for item in results)
        state["last_run"] = {"checked_at": checked_at, "risk_count": len(results), "baseline_advanced": bool(advance_baseline and all_complete)}
        if advance_baseline and all_complete:
            state["last_complete_run"] = {"checked_at": checked_at}
        write_json(STATE_PATH, state)

    return results, state
