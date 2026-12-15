"""Offline regression replay of the December monitor incidents."""
import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import config
import risk
import procedure
import reminders


class QualityReplay(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        for module, attr, filename in (
            (risk, "STATE_PATH", "risk.json"),
            (procedure, "STATE_PATH", "procedure.json"),
            (reminders, "REMINDER_PATH", "reminders.json"),
        ):
            p = patch.object(module, attr, Path(self.tmp.name) / filename)
            p.start()
            self.addCleanup(p.stop)
        self.configs = config.load_risks()
        self.health = [{"source_id": sid, "status": "checked_no_new"}
                       for sid in set().union(*risk.RISK_SOURCE_IDS.values())]
        # Recreate a previously initialized comparison state, not production state.
        risk.STATE_PATH.write_text(json.dumps({"schema_version": 3, "risks": {
            r["id"]: {"baseline_created_at": "2026-12-11", "baseline_seen_fingerprints": []}
            for r in self.configs if r["id"] != "pfz"
        }}))

    def report(self, day):
        return json.loads((config.REPO_ROOT / "data/monitor/reports" / (day + ".json")).read_text())

    def findings(self, day):
        return [s for row in self.report(day)["risks"] for s in row["sources"]]

    def run_risks(self, findings, health=None):
        rows, _ = risk.check_risks(self.configs, findings, persist=True,
                                  source_runs=self.health if health is None else health)
        return {r["risk_id"]: r for r in rows}

    def test_ubs_three_to_one_and_repeat(self):
        first = self.run_risks(self.findings("2026-12-12"))
        self.assertEqual(1, first["ubs"]["new_items"])
        for day in ("2026-12-13", "2026-12-15"):
            self.assertEqual(0, self.run_risks(self.findings(day))["ubs"]["new_items"])

    def test_ahv_false_positives_and_true_positive(self):
        for day in ("2026-12-12", "2026-12-15"):
            self.assertEqual(0, self.run_risks(self.findings(day))["ahv13"]["new_items"])
        row = {"source_id": "ch-bund-news", "title": "Finanzierung der 13. AHV-Rente",
               "fingerprint": "actual-ahv"}
        self.assertEqual(1, self.run_risks([row])["ahv13"]["new_items"])

    def test_radar_not_aircraft(self):
        self.assertEqual(0, self.run_risks(self.findings("2026-12-12"))["f35"]["new_items"])

    def test_patriot_once(self):
        self.assertEqual(1, self.run_risks(self.findings("2026-12-12"))["patriot"]["new_items"])
        self.assertEqual(0, self.run_risks(self.findings("2026-12-15"))["patriot"]["new_items"])

    def test_pfz_from_actual_news(self):
        article = next(s for n in self.report("2026-12-15")["news"]
                       for s in n["sources"] if "Personenverkehr" in s["title"])
        finding = dict(article, source_id=article["id"],
                       fingerprint=hashlib.sha256(article["url"].encode()).hexdigest())
        self.assertEqual(1, self.run_risks([finding])["pfz"]["new_items"])
        self.assertEqual(0, self.run_risks([finding])["pfz"]["new_items"])

    def test_partial_health_keeps_unconfirmed_finding(self):
        health = [dict(s, status="unreachable") if s["source_id"] == "ch-finma"
                  else s for s in self.health]
        first = self.run_risks(self.findings("2026-12-12"), health)
        self.assertFalse(first["ubs"]["baseline_advanced"])
        self.assertEqual("incomplete", first["ubs"]["status"])
        self.assertTrue(first["patriot"]["baseline_advanced"])
        second = self.run_risks(self.findings("2026-12-12"))
        self.assertEqual(1, second["ubs"]["new_items"])
        self.assertEqual(0, second["patriot"]["new_items"])

    def test_open_review_preserved_on_partial_run(self):
        first = self.run_risks(self.findings("2026-12-12"))
        reminders.update_reminders([], list(first.values()), [], True)
        second = self.run_risks([], [])
        state = reminders.update_reminders([], list(second.values()), [], True, "incomplete")
        item = state["items"]["risk:ubs:website-review"]
        self.assertEqual("open", item["status"])
        self.assertEqual(1, len(item["sources"]))

    def test_procedure_valid_page_advances_failed_page_does_not(self):
        watch = {"id": "test", "urls": {"good": "https://example.org/good",
                 "bad": "https://example.org/bad"}}
        def fetch(url):
            if url.endswith("bad"):
                raise TimeoutError("fixture")
            return 200, url, b"<p>new status</p>"
        procedure.STATE_PATH.write_text(json.dumps({"schema_version": 5, "pages": {
            "test:good": {"baseline_fingerprint": "old"},
            "test:bad": {"baseline_fingerprint": "old-bad"}
        }}))
        with patch.object(procedure, "_fetch", side_effect=fetch):
            first, _ = procedure.check_procedure_watches([watch], persist=True)
            second, _ = procedure.check_procedure_watches([watch], persist=True)
        self.assertEqual("changed", first[0]["status"])
        self.assertEqual("unchanged", second[0]["status"])
        self.assertEqual("unreachable", second[1]["status"])
        self.assertEqual("old-bad", procedure._load_state()["pages"]["test:bad"]["baseline_fingerprint"])


if __name__ == "__main__":
    unittest.main()
