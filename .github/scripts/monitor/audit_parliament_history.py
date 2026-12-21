"""Read-only retrospective parliamentary RSS/detail/selection audit."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import io
import json
import os
from pathlib import Path
import zipfile

from audit_authority_history import api, API, ROOT
from fetch import SOURCE_REGISTRY, _fetch_rss_findings, _request
from parliament_news import is_parliament_news, fetch_parliament_news, enrich_parliament_finding
from eventize import score_finding
from url_identity import canonical_url

def inspect(raw, rows, errors, artifact_id):
    discovery = raw.get("news_discovery", {})
    traces = {canonical_url(t["url"]): t for t in discovery.get("selection_trace", []) if t.get("url")}
    runs = [r for r in discovery.get("source_runs", []) if r.get("source_id") == "ch-parlament"]
    if not runs:
        errors.append({"artifact": artifact_id, "error": "parliament_source_missing"})
    for run in runs:
        if run.get("status") not in {"new_publication", "checked_no_new"}:
            errors.append({"artifact": artifact_id, "error": run.get("error") or run.get("status")})
        for f in run.get("findings", []):
            url = canonical_url(f.get("url", ""))
            if not is_parliament_news(url):
                continue
            row = rows.setdefault(url, {"title": f["title"], "url": url, "finding": f, "observations": []})
            trace = traces.get(url, {})
            row["observations"].append({"artifact": artifact_id, "fetched_at": f.get("fetched_at"),
                "rss_published_at": f.get("published_at"), "score": trace.get("relevance_score"),
                "novelty_score": trace.get("novelty_score"), "selected": trace.get("final_selected"),
                "outcome": trace.get("exclusion_reason") or trace.get("final_outcome") or "not_in_selection_trace"})

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--since", default="2026-12-01")
    p.add_argument("--output", default="parliament-history-audit.json")
    args = p.parse_args()
    rows, errors, delivered, processed = {}, [], set(), 0
    for path in ROOT.rglob("*.json"):
        try:
            j = json.loads(path.read_text())
            if not isinstance(j, dict) or str(j.get("date", "")) < args.since:
                continue
            for item in j.get("news", []):
                for s in [item.get("source"), *(item.get("sources") or [])]:
                    if isinstance(s, dict):
                        delivered.add(canonical_url(s.get("original_url") or s.get("url") or ""))
        except (OSError, ValueError, TypeError):
            continue
    repo = os.environ["GITHUB_REPOSITORY"]
    for page in range(1, 101):
        batch = api(f"{API}/repos/{repo}/actions/artifacts?name=monitor-daily-run&per_page=100&page={page}").get("artifacts", [])
        if not batch:
            break
        for a in batch:
            if a.get("created_at", "")[:10] < args.since:
                continue
            try:
                if a.get("expired"):
                    raise ValueError("expired artifact")
                with zipfile.ZipFile(io.BytesIO(api(f"{API}/repos/{repo}/actions/artifacts/{a['id']}/zip", archive=True))) as z:
                    raw = json.loads(z.read(next(n for n in z.namelist() if n.endswith("monitor-daily-run.json"))))
                inspect(raw, rows, errors, a["id"])
                processed += 1
            except Exception as exc:
                errors.append({"artifact": a["id"], "error": str(exc)[:200]})
        if len(batch) < 100 or all(a.get("created_at", "")[:10] < args.since for a in batch):
            break
    else:
        errors.append({"error": "artifact pagination safety limit"})
    # Independent current source inventory; disclose if the server's RSS window
    # does not actually span the requested period.
    oldest = None
    feed_urls = set()
    try:
        source = next(s for s in SOURCE_REGISTRY if s["id"] == "ch-parlament")
        src = dict(source, url=source["url"].replace("rowlimit=200", "rowlimit=500"))
        feed, _, status = _fetch_rss_findings(src, 500)
        if status != 200 or not feed:
            # Some SharePoint feeds reject a larger rowlimit or return an empty
            # feed with HTTP 200. Retry the configured, known endpoint.
            feed, _, status = _fetch_rss_findings(source, min(200, int(source.get("max_findings", 200))))
        if status != 200 or not feed:
            raise ValueError(f"RSS HTTP {status}; no articles returned")
        for f in feed:
            url = canonical_url(f.get("url", ""))
            if is_parliament_news(url):
                feed_urls.add(url)
                rows.setdefault(url, {"title": f["title"], "url": url, "finding": f, "observations": []})
    except Exception as exc:
        errors.append({"error": "independent_feed: "+str(exc)[:200]})
    def verify(row):
        f = row.pop("finding")
        detail = fetch_parliament_news(row["url"], _request)
        if detail:
            enrich_parliament_finding(f, detail)
            row.update(published_at=f["published_at"], timeline=f["parliament_timeline"],
                       rescored_relevance=score_finding(f, [])[0], detail_status="verified")
        else:
            row.update(published_at=f.get("published_at"), detail_status="unavailable")
        # A pre-filter selection trace does not prove that an item appeared
        # in the public monitor. Keep the two signals separate.
        row["delivered"] = row["url"] in delivered
        row["selected_in_trace"] = any(o.get("selected") is True for o in row["observations"])
        row["captured"] = bool(row["observations"])
        return row
    with ThreadPoolExecutor(max_workers=8) as executor:
        findings = list(executor.map(verify, rows.values()))
    feed_dates = [r["published_at"][:10] for r in findings
                  if r["url"] in feed_urls and r.get("detail_status") == "verified" and r.get("published_at")]
    oldest = min(feed_dates, default=None)
    if not oldest or oldest > args.since:
        errors.append({"error": "independent_feed_does_not_cover_entire_period", "oldest": oldest})
    if any(r["url"] in feed_urls and r.get("detail_status") != "verified" for r in findings):
        errors.append({"error": "independent_feed_contains_unverified_details"})
    findings = [r for r in findings if (r.get("published_at") or "9999")[:10] >= args.since]
    result = {"since": args.since, "artifacts_processed": processed, "independent_feed_oldest": oldest,
              "errors": errors, "findings": findings, "total": len(findings),
              "not_captured": sum(not r["captured"] for r in findings),
              "not_delivered": sum(not r["delivered"] for r in findings),
              "detail_unavailable": sum(r["detail_status"] != "verified" for r in findings),
              "timeline_review": [r for r in findings if r.get("timeline")]}
    Path(args.output).write_text(json.dumps(result, ensure_ascii=False, indent=2)+"\n")
    print({k:v for k,v in result.items() if k not in {"findings", "timeline_review"}})
    return int(bool(errors) or not processed or result["detail_unavailable"] > 0)

if __name__ == "__main__":
    raise SystemExit(main())

