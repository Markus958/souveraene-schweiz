import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from codex_nzz_handoff import convert_report


def report():
    return {
        "schema_version": 1,
        "origin": "codex_nzz_scout",
        "date": "2026-11-29",
        "edition": "nzzas",
        "post_candidates": [{
            "title": "Der Teufel steckt im Paragrafen",
            "section": "Wirtschaft",
            "page": 36,
            "summary": "Die Umfrage beschreibt Belastungen für Schweizer Firmen.",
            "raw_scores": [5, 5, 5, 5, 5, 5, 4, 3],
            "post_potential": 9.3,
        }],
    }


class CodexNzzHandoffTests(unittest.TestCase):
    def test_valid_issue_preserves_article_and_exact_score(self):
        events = convert_report(report(), "2026-11-29", "nzzas")
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["codex_post_potential"], 9.3)
        self.assertEqual(events[0]["sources"][0]["page"], 36)
        self.assertEqual(events[0]["sources"][0]["source_role"], "early_epaper")

    def test_wrong_issue_or_unearned_score_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "date or edition"):
            convert_report(report(), "2026-11-28", "nzzas")
        wrong = report()
        wrong["post_candidates"][0]["post_potential"] = 9.5
        with self.assertRaisesRegex(ValueError, "differs"):
            convert_report(wrong, "2026-11-29", "nzzas")

    def test_repeated_candidate_is_rejected(self):
        duplicate = report()
        duplicate["post_candidates"].append(dict(duplicate["post_candidates"][0]))
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            convert_report(duplicate, "2026-11-29", "nzzas")


if __name__ == "__main__":
    unittest.main()
