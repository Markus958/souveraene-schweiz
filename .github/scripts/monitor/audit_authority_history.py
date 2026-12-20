"""Read-only retrospective audit of excluded official notices in daily artifacts."""
from __future__ import annotations
import argparse
import io
import json
import os
from pathlib import Path
import re
import urllib.request
import zipfile

from federal_notice import is_federal_notice, fetch_federal_notice
from fetch import _request
from url_identity import canonical_url
from eventize import score_finding

API = "https://api.github.com"
ROOT = Path("data/monitor/reports")


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def api(url: str, *, archive=False):
    token = os.environ["GH_TOKEN"]
    request = urllib.request.Request(url, headers={
        "Authorization": "Bearer " + token,
        "Accept": "application/vnd.github+json",
        "User-Agent": "souveraene-schweiz-authority-audit",
    })
    if not archive:
        with urllib.request.urlopen(request, timeout=60) as response:
            return json.load(response)
    # Do not send the repository token to the temporary storage host.
    try:
        with urllib.request.build_opener(NoRedirect()).open(request, timeout=60) as response:
            return response.read()
    except urllib.error.HTTPError as exc:
        if exc.code not in (301, 302, 303, 307, 308):
            raise
        target = exc.headers["Location"]
        if not target.startswith("https://"):
            raise ValueError("Non-HTTPS artifact redirect")
    with urllib.request.urlopen(target, timeout=120) as response:
        return response.read()


def official(finding):
    url = str(finding.get("original_url") or finding.get("url") or "")
    return finding.get("source_class") == "A" and (
        is_federal_notice(url) or finding.get("source_type") == "amtliche_mitteilung"
    )


def inspect_run(raw, delivered, excluded):
    traces = {canonical_url(str(t.get("url") or "")): t for t in
              raw.get("news_discovery", {}).get("selection_trace", []) if t.get("url")}
    for run in raw.get("news_discovery", {}).get("source_runs", []):
        for f in run.get("findings", []):
            if not official(f):
                continue
            url = canonical_url(str(f.get("original_url") or f.get("url") or ""))
            if not url or url in delivered:
                continue
            trace = traces.get(url, {})
            row = excluded.setdefault(url, {"url": url, "title": f.get("title"), 
                "published_at": f.get("published_at"), "first_seen": f.get("fetched_at"),
                "last_seen": f.get("fetched_at"), "sources": [], "outcomes": [],
                "max_relevance": 0, "finding": f})
            row["last_seen"] = max(str(row.get("last_seen") or ""), str(f.get("fetched_at") or ""))
            if f.get("subtitle") and not row["finding"].get("subtitle"):
                row["finding"] = f
                row["title"] = f.get("title")
            row["published_at"] = row["published_at"] or f.get("published_at")
            row["max_relevance"] = max(row["max_relevance"], int(trace.get("relevance_score") or 0))
            for key, value in [("sources", f.get("source_id")), ("outcomes", trace.get("exclusion_reason") or "not_in_selection_trace")]:
                if value and value not in row[key]:
                    row[key].append(value)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--since", default="2026-12-01")
    parser.add_argument("--output", default="authority-history-audit.json")
    args = parser.parse_args()
    repo = os.environ["GITHUB_REPOSITORY"]
    delivered, report_count = set(), 0
    for path in ROOT.rglob("*.json"):
        if not (path.parent == ROOT or "runs" in path.parts):
            continue
        try:
            j = json.loads(path.read_text())
        except (OSError, ValueError):
            continue
        if not isinstance(j, dict) or not re.fullmatch(r"20\d\d-\d\d-\d\d", str(j.get("date") or "")) or j["date"] < args.since:
            continue
        report_count += 1
        for item in j.get("news", []):
            for source in [item.get("source"), *(item.get("sources") or [])]:
                if isinstance(source, dict):
                    delivered.add(canonical_url(str(source.get("original_url") or source.get("url") or "")))
    excluded, errors, processed, dates = {}, [], 0, set()
    for page in range(1, 101):
        artifacts = api(f"{API}/repos/{repo}/actions/artifacts?name=monitor-daily-run&per_page=100&page={page}").get("artifacts", [])
        if not artifacts:
            break
        for a in artifacts:
            created = str(a.get("created_at", ""))[:10]
            if created < args.since:
                continue
            if a.get("expired"):
                errors.append({"artifact_id": a["id"], "date": created, "error": "expired"})
                continue
            try:
                with zipfile.ZipFile(io.BytesIO(api(f"{API}/repos/{repo}/actions/artifacts/{a['id']}/zip", archive=True))) as z:
                    name = next(n for n in z.namelist() if n.endswith("monitor-daily-run.json"))
                    raw = json.loads(z.read(name))
                inspect_run(raw, delivered, excluded)
                processed += 1
                dates.add(created)
            except Exception as exc:
                errors.append({"artifact_id": a["id"], "date": created, "error": type(exc).__name__})
        if len(artifacts) < 100 or all(str(a.get("created_at", ""))[:10] < args.since for a in artifacts):
            break
    else:
        errors.append({"error":"pagination_safety_limit"})
    # Reverify high-potential notices without promoting historical items to today.
    for row in excluded.values():
        finding = row.pop("finding")
        if row["max_relevance"] >= 8 or (is_federal_notice(row["url"]) and not row["published_at"]):
            detail = fetch_federal_notice(row["url"], _request)
            if detail:
                finding["article_text"] = detail["article_text"]
                finding["official_release_verified"] = True
                row["verified_published_date"] = detail["published_date"]
                row["rescored_relevance"] = score_finding(finding, [])[0]
                row["review_status"] = "verified_historical_review"
            else:
                row["review_status"] = "verification_pending"
        else:
            row["review_status"] = "excluded_candidate"
    result = {"since": args.since, "archived_reports_compared": report_count,
              "artifacts_processed": processed, "artifact_dates": sorted(dates),
              "errors": errors, "excluded_official_count": len(excluded),
              "findings": sorted(excluded.values(), key=lambda r: (-max(r["max_relevance"], r.get("rescored_relevance",0)), r["url"]))}
    Path(args.output).write_text(json.dumps(result, ensure_ascii=False, indent=2)+"\n")
    print(f"Reports {report_count}; artifacts {processed}; excluded {len(excluded)}; errors {len(errors)}")
    return int(bool(errors) or not processed)


if __name__ == "__main__":
    raise SystemExit(main())
