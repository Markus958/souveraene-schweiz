from datetime import datetime, timezone
import json
import tempfile
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import authority_mail
import fetch

NOW = datetime(2026, 12, 18, 20, tzinfo=timezone.utc)

class AuthorityMailTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "authority_mail.json"
        self.payload = {
            "schema_version": 1, "status": "success", "revision": "rev1",
            "checked_at": "2026-12-18T19:45:00Z",
            "last_successful_check_at": "2026-12-18T19:45:00Z",
            "findings": [{
                "title": "Bundesrat beschliesst neue Eigenmittelregeln für UBS",
                "summary": "Eine amtliche Mitteilung zu den Eigenmitteln.",
                "url": "https://www.efd.admin.ch/de/newnsb/test",
                "published_at": "2026-12-18", "source_id": "ch-efd",
            }],
        }
    def load(self):
        self.path.write_text(json.dumps(self.payload), encoding="utf-8")
        return authority_mail.load_handoff(self.path, NOW)
    def test_valid_public_original(self):
        rows, diag = self.load()
        self.assertEqual(rows[0]["source_id"], "ch-efd")
        self.assertFalse(diag["feed_stale"])
        with patch.object(fetch, "load_handoff", return_value=(rows, diag)):
            findings, _, status, diagnostics = fetch._fetch_authority_handoff({}, 200)
        self.assertEqual(status, 200)
        self.assertEqual(findings[0]["source_class"], "A")
        self.assertEqual(findings[0]["source_id"], "ch-efd")
        self.assertEqual(findings[0]["discovery_channel"]["id"], "gmail-newsletters")
        self.assertEqual(diagnostics["handoff_revision"], "rev1")
    def test_failed_check_keeps_previous_findings(self):
        self.payload["status"] = "failed"
        rows, diag = self.load()
        self.assertEqual(len(rows), 1)
        self.assertTrue(diag["feed_stale"])
    def test_initial_failed_check(self):
        self.payload['status'] = 'failed'
        self.payload['last_successful_check_at'] = None
        self.payload['findings'] = []
        rows, diag = self.load()
        self.assertFalse(rows)
        self.assertIsNone(diag['last_successful_gmail_fetch_at'])
        self.assertTrue(diag['feed_stale'])
    def test_stale(self):
        self.payload["last_successful_check_at"] = "2026-12-18T16:00:00Z"
        self.assertTrue(self.load()[1]["feed_stale"])
    def test_reject_private_fields(self):
        self.payload["findings"][0]["email_body"] = "private"
        with self.assertRaises(ValueError):
            self.load()
    def test_reject_tracking_and_nonofficial_domains(self):
        for url in ["https://example.com/article", "https://www.efd.admin.ch/de/news?utm_source=test", "https://admin.ch.evil.example/article"]:
            self.payload["findings"][0]["url"] = url
            with self.assertRaises(ValueError):
                self.load()
    def test_deduplicate_mirrors(self):
        row = dict(self.payload["findings"][0], url="https://admin.ch/de/newnsb/test")
        self.payload["findings"].append(row)
        with self.assertRaises(ValueError):
            self.load()
    def test_reject_mismatched_source(self):
        self.payload["findings"][0]["source_id"] = "eu-council"
        rows, diag = self.load()
        with patch.object(fetch, "load_handoff", return_value=(rows, diag)):
            with self.assertRaises(ValueError):
                fetch._fetch_authority_handoff({}, 200)

if __name__ == "__main__":
    unittest.main()
