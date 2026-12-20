"""Regression based on the 18 Dec 2026 MRA case, with a minimal HTML fixture."""
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import fetch
import federal_notice
import eventize
import archive
import filter_report_freshness as freshness
import post_quality_guard as guard

URL = "https://www.admin.ch/de/newnsb/iuDswIxO0THw"
TITLE = "Inkrafttreten der revidierten Maschinenverordnung und erleichterter Zugang zum EU-Markt"
LEAD = "Am 20. Januar 2027 tritt die revidierte Maschinenverordnung in Kraft. Die Schweiz und die EU haben sich heute auf eine Lösung geeinigt."
HTML = f"<main><p>Medienmitteilung</p><p>Veröffentlicht am 18. Dezember 2026</p><h1>{TITLE}</h1><p>{LEAD}</p><p>Das Maschinenkapitel des MRA wurde aktualisiert. Bilaterale III.</p></main>"
SOURCE = next(s for s in fetch.SOURCE_REGISTRY if s["id"] == "ch-bund-news")


class FederalNoticeRegression(unittest.TestCase):
    def test_verified_date_from_visible_press_release_not_deadline(self):
        detail = federal_notice.parse_federal_notice(HTML)
        self.assertEqual(detail["published_date"], "2026-12-18")
        self.assertIn("MRA", detail["article_text"])
        self.assertEqual({}, federal_notice.parse_federal_notice("<p>Veröffentlicht am 18. Dezember 2026</p><p>20. Januar 2027</p>"))

    def test_fetch_and_selection(self):
        record = {"title": TITLE, "url": URL, "lead": LEAD}
        def request(url, **kwargs):
            if url == URL:
                return HTML.encode(), URL, 200, "text/html"
            offset = int(parse_qs(urlsplit(url).query)["offset"][0])
            return json.dumps([record] if offset == 0 else []).encode(), url, 200, "application/json"
        with patch.object(fetch, "_request", side_effect=request):
            findings, _, status = fetch._fetch_nsb_findings(SOURCE, 1)
        self.assertEqual(status, 200)
        self.assertEqual(len(findings), 1)
        found = findings[0]
        self.assertTrue(found["official_release_verified"])
        self.assertEqual(found["published_at"][:10], "2026-12-18")
        self.assertEqual(found["original_source"]["source_confidence"]["basis"], "verified_public_federal_notice")
        events = eventize.build_events(findings, [])
        self.assertGreaterEqual(events[0]["score"], 16)
        events[0]["status"] = "Neu"
        item = archive._event_view(events[0], freshness.datetime(2026, 12, 18, 18, tzinfo=freshness.ZURICH))
        self.assertTrue(freshness._fresh(item, "2026-12-18"))
        self.assertTrue(guard._apply(freshness._quality(item))["quality_qualified"])

    def test_pagination_and_failure(self):
        def request(url, **kwargs):
            offset = int(parse_qs(urlsplit(url).query)["offset"][0])
            page = [{"title": f"Notice {offset+i}", "url": f"https://example.org/{offset+i}"} for i in range(2)] if offset < 4 else []
            return json.dumps(page).encode(), url, 200, "application/json"
        with patch.object(fetch, "_request", side_effect=request):
            findings, _, _ = fetch._fetch_nsb_findings(SOURCE, 2)
        self.assertEqual(len(findings), 4)
        repeat = json.dumps([{"title":"Notice","url":"https://example.org/1"}]).encode()
        with patch.object(fetch, "_request", return_value=(repeat, URL, 200, "application/json")):
            with self.assertRaisesRegex(RuntimeError, "repeated"):
                fetch._fetch_nsb_findings(SOURCE, 1)

    def test_retry_unknown_and_no_false_freshness(self):
        item = {"event_id": "e", "headline": TITLE, "summary": LEAD, "source": {"url": URL, "title": TITLE, "subtitle": LEAD, "class": "A"}}
        pending = freshness._record_pending({}, [item], set(), "2026-12-18")
        self.assertEqual(list(pending.values())[0]["status"], "pending_date")
        self.assertEqual(len(freshness._retry_candidates(pending, set(), "2026-12-19")), 1)
        item["published_date"] = "2026-12-18"
        self.assertFalse(freshness._fresh(item, "2026-12-19"))
        pending = freshness._record_pending(pending, [item], set(), "2026-12-19")
        self.assertEqual(list(pending.values())[0]["status"], "recovered_historical")
        self.assertFalse(freshness._retry_candidates(pending, set(), "2026-12-20"))

class HistoricalAuditRegression(unittest.TestCase):
    def test_excluded_release_deduped_across_runs_and_mirrors(self):
        from audit_authority_history import inspect_run
        from url_identity import canonical_url
        f = {"source_class": "A", "source_id": "ch-bund-news", "url": URL, "title": TITLE, "subtitle": LEAD}
        raw = {"news_discovery": {"source_runs": [{"findings": [f]}], "selection_trace": [
            {"url": URL, "relevance_score": 9, "exclusion_reason": "freshness_unknown_or_not_today_or_post_potential_below_5"}]}}
        excluded = {}
        inspect_run(raw, set(), excluded)
        inspect_run(raw, set(), excluded)
        self.assertEqual(1, len(excluded))
        self.assertEqual(9, list(excluded.values())[0]["max_relevance"])
        excluded = {}
        inspect_run(raw, {canonical_url(URL)}, excluded)
        self.assertFalse(excluded)
