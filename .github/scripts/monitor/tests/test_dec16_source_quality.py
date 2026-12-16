"""Regression tests for the December 16 source and treaty selection failures."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import config
import fetch
import filter_report_freshness as freshness
import post_quality_guard as guard


class December16Regression(unittest.TestCase):
    def example(self, **overrides):
        # Original source metadata from the rejected December 16 NZZ article.
        headline = "«Kasperlitheater» im Parlament: Die Debatte zu den EU-Verträgen bringt einen neuen Rekord und neue Fragen"
        subtitle = "Die SVP dominiert die EU-Debatte mit ihren vielen Fragen, unterliegt aber in den Abstimmungen. Im Nationalrat setzt sich bis jetzt die Allianz von FDP, Mitte und Ratslinken durch."
        source = {"id": "nzz-schweiz", "class": "B", "title": headline, "subtitle": subtitle}
        return dict({"headline": headline, "summary": subtitle, "source": source, "sources": [source],
                     "status": "Neu", "freshness_basis": "published_today"}, **overrides)

    def test_actual_treaty_article_qualifies_both_stages(self):
        item = guard._apply(freshness._quality(self.example()))
        self.assertTrue(item["quality_qualified"])
        self.assertIn("new-action:swiss-eu-parliamentary-outcome", item["quality_reasons"])

    def test_treaty_preview_not_elevated_without_outcome(self):
        title = "Nationalrat debattiert morgen über die EU-Verträge"
        source = {"id": "nzz-schweiz", "title": title, "subtitle": "Die Sitzung beginnt am Morgen."}
        item = self.example(headline=title, summary=source["subtitle"], source=source, sources=[source])
        self.assertFalse(guard._apply(freshness._quality(item))["quality_qualified"])

    def test_duplicate_does_not_get_new_signal(self):
        item = self.example(status="Duplikat")
        self.assertFalse(freshness._parliamentary_treaty_outcome(item))
        self.assertFalse(guard._apply(freshness._quality(item))["quality_qualified"])

    def test_foreign_or_generated_context_does_not_get_new_signal(self):
        title = "Österreichs Nationalrat: Bei den EU-Verträgen setzt sich die Koalition durch"
        source = {"id": "nzz-international", "title": title, "url": "https://example.org/international/news"}
        item = self.example(headline=title, summary="Schweiz", source=source, sources=[source],
                            why_important="Schweiz-Relevanz")
        self.assertFalse(freshness.swiss_eu_treaty_context(item))
        self.assertFalse(guard._apply(freshness._quality(item))["quality_qualified"])

    def test_sem_config_and_new_article_link(self):
        source = next(s for s in config.load_sources() if s["id"] == "ch-sem")
        self.assertEqual("https://www.sem.admin.ch/de/medienmitteilungen", source["url"])
        self.assertEqual(("A", "P1"), (source["class"], source["priority"]))
        html = """<a href="/de/kontakt">Kontakt und Medienauskünfte beim Staatssekretariat</a>
        <a href="/de/newnsb/sFskNp13Edxh">Mehr über «Neue Phase der Migrationszusammenarbeit mit Marokko»</a>"""
        with patch.object(fetch, "_fetch_html", return_value=(html, source["url"], 200)):
            findings, _, status = fetch._fetch_html_findings(source, 30)
        self.assertEqual(200, status)
        self.assertEqual(1, len(findings))
        self.assertEqual("https://www.sem.admin.ch/de/newnsb/sFskNp13Edxh", findings[0]["url"])


if __name__ == "__main__":
    unittest.main()
