"""Regression cases from the 7–20 Dec audit, without network dependencies."""
import sys
import tempfile
import json
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import fetch
import eventize
import archive
import archive_runs
import filter_report_freshness as fresh
import post_quality_guard as guard
from editorial_core import core_event

CASES = [
    ("Bundespräsident Guy Parmelin unterzeichnet modernisiertes Freihandelsabkommen mit dem Vereinigten Königreich", "Die Schweiz unterzeichnet das Abkommen.", "aussenhandel"),
    ("Bundesrat vereinfacht Meldeverfahren für Dienstleistungserbringende aus der EU", "Der Bundesrat hat eine Änderung verabschiedet.", "schweiz-eu"),
    ("Asylstatistik November 2026", "15 Prozent weniger Asylgesuche.", "migration"),
    ("Lohnmassnahmen 2027", "Teuerungsausgleich für das Bundespersonal.", "bundesfinanzen"),
    ("Die Bundesverwaltung legt eine einheitliche Datenstrategie fest", "Der Bundesrat verabschiedet die Strategie.", "verwaltung"),
    ("Entflechtung 27: Bund und Kantone starten zweite Projektphase", "Das Mandat wurde verabschiedet.", "foederalismus"),
    ("Gesundheitswesen: Bundesrat legt Kostenziele für 2028 bis 2031 fest", "Die Kostenziele sind beschlossen.", "gesundheitsfinanzen"),
]

def verified_finding(title, summary):
    cfg = next(s for s in fetch.SOURCE_REGISTRY if s["id"] == "ch-bund-news")
    item = fetch._finding(cfg, title, "https://www.admin.ch/de/newnsb/test", "2026-12-18T10:00:00Z",
                          published_at="2026-12-18", subtitle=summary)
    item["official_release_verified"] = True
    return item

class RepairRegression(unittest.TestCase):
    def test_all_seven_reference_cases_pass_discovery_freshness_and_guard(self):
        for title, summary, expected in CASES:
            with self.subTest(title=title):
                events = eventize.build_events([verified_finding(title, summary)], [])
                self.assertEqual(1, len(events))
                self.assertGreaterEqual(events[0]["score"], 16)
                view = archive._event_view(events[0], datetime(2026, 12, 18, tzinfo=timezone.utc))
                self.assertTrue(fresh._fresh(view, "2026-12-18"))
                result = guard._apply(fresh._quality(view))
                self.assertTrue(result["quality_qualified"])
                self.assertEqual(expected, result["editorial_core"])
                self.assertTrue(result["verified_core"])

    def test_media_freihandel_and_unrelated_article(self):
        source = {"id": "nzz-latest", "class": "B", "title": "Die Schweiz und Grossbritannien trotzen dem Trend zum Protektionismus – und setzen auf Freihandel",
                  "subtitle": "Der britische Premierminister und Bundespräsident haben ein modernisiertes Freihandelsabkommen unterzeichnet."}
        item = {"source": source, "headline": source["title"], "freshness_basis": "published_today"}
        self.assertTrue(guard._apply(fresh._quality(item))["quality_qualified"])
        self.assertFalse(core_event({"source":{"id":"nzz-latest","class":"B","title":"Umstrittene Stopfleber"}})[0])
        self.assertFalse(core_event({"source":{"id":"nzz-international","class":"B","title":"Frankreich unterzeichnet Freihandelsabkommen – Schweiz als Vorbild"}})[0])

    def test_bfs_official_asset_and_partial_isolation(self):
        rows = [{"source_id": "ch-bfs", "url": "https://statistik.admin.ch/de/asset/37090816",
                 "title": "BFS-Museumsstatistik", "summary": "Öffentliche Statistik.", "published_at": "2026-12-21"},
                {"source_id": "eu-council", "url": "https://www.admin.ch/de/newnsb/wrong",
                 "title": "Mismatch", "summary": "Not valid.", "published_at": "2026-12-21"}]
        with patch.object(fetch, "load_handoff", return_value=(rows, {"feed_stale": False, "handoff_revision": "r"})):
            findings, _, status, diag = fetch._fetch_authority_handoff({}, 200)
        self.assertEqual(200, status)
        self.assertEqual(1, len(findings))
        self.assertTrue(findings[0]["official_release_verified"])
        self.assertTrue(diag["feed_stale"])
        self.assertEqual(1, diag["handoff_rejected_source_count"])

    def test_catchup_not_today_and_not_repeated_across_days(self):
        event = eventize.build_events([verified_finding(*CASES[0][:2])], [])[0]
        item = archive._event_view(event, datetime(2026, 12, 18, tzinfo=timezone.utc))
        self.assertFalse(fresh._fresh(item, "2026-12-19"))
        item["freshness_basis"] = "authority_catchup"
        item = fresh._quality(item)
        self.assertTrue(item["quality_qualified"])
        with tempfile.TemporaryDirectory() as tmp, patch.object(archive_runs, "REPORT_DIR", Path(tmp)), patch.object(archive_runs, "RUNS_DIR", Path(tmp)/"runs"):
            current = {"date": "2026-12-19", "generated_at": "2026-12-19T10:00:00+01:00",
                       "news": [], "news_candidates": [], "news_catchup": [item]}
            archive_runs._filter_authority_catchup(current)
            self.assertEqual(1, len(current["news_catchup"]))
            (Path(tmp)/"2026-12-19.json").write_text(json.dumps(current))
            follow = {**current, "date": "2026-12-20", "generated_at": "2026-12-20T10:00:00+01:00"}
            archive_runs._filter_authority_catchup(follow)
            self.assertFalse(follow["news_catchup"])
            self.assertEqual("2026-12-18", item["published_date"])
