import unittest
from unittest.mock import patch
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import fetch, parliament_news as p, eventize, archive, filter_report_freshness as fresh, post_quality_guard as guard

URL = "https://www.parlament.ch/de/services/news/Seiten/2026/20261203093037807194158159026_bsd061.aspx"
TITLE = "SDA-MELDUNG Nationalrat berät über sechs Tage das umstrittene EU-Vertragspaket"
HTML = "<main>Donnerstag, 03. Dezember 2026 09h30<div>SDA-Meldung Bern/Brüssel</div><h1>"+TITLE+"</h1><p>Der Nationalrat befasst sich mit den Bilateralen III.</p><h3>Abstimmung wohl erst 2028</h3><p>Die Abstimmung dürfte 2028 stattfinden.</p></main>"
class ParliamentRegression(unittest.TestCase):
    def test_hidden_signal_survives_final_guard(self):
        source = next(s for s in fetch.SOURCE_REGISTRY if s["id"]=="ch-parlament")
        finding = fetch._finding(source,TITLE,URL,"2026-12-03T18:42:00Z",published_at="2026-12-03T07:30:00Z",subtitle="Der Nationalrat nimmt das EU-Vertragspaket in Angriff.")
        with patch.object(fetch,"_fetch_rss_findings",return_value=([finding],source["url"],200)), patch.object(fetch,"_request",return_value=(HTML.encode(),URL,200,"text/html")):
            result=fetch.fetch_source(source,200)
        f=result["findings"][0]
        self.assertEqual(f["published_at"],"2026-12-03T08:30:00+00:00")
        self.assertEqual(f["source_type"],"medienbericht")
        self.assertEqual(f["parliament_timeline"][0]["year"],2028)
        e=eventize.build_events([f],[])[0]
        item=archive._event_view(e,fresh.datetime(2026,12,3,20,tzinfo=fresh.ZURICH))
        self.assertTrue(fresh._fresh(item,"2026-12-03"))
        item=guard._apply(fresh._quality(item))
        self.assertTrue(item["quality_qualified"],item)
        guard._promote_primary_source(item)
        self.assertIn("2028",item["summary"])
        self.assertFalse(fresh._fresh(item,"2026-12-04"))
        self.assertEqual(item["source"]["official_context"],"")
    def test_existing_year_does_not_get_timeline_bonus_again(self):
        item={"status":"Duplikat", "headline": TITLE, "summary":"Abstimmung erwartet.",
              "freshness_basis":"published_today", "sources":[{"parliament_detail_status":"verified",
                  "parliament_timeline":[{"kind":"referendum_timing","year":2028}]}]}
        self.assertNotIn("new-action:swiss-eu-parliamentary-timeline",fresh._novelty_score(item)[1])
    def test_unrelated_year_and_missing_stamp(self):
        self.assertFalse(p.timeline_signals("Abstimmung wohl erst 2028 über das Budget"))
        self.assertFalse(p.parse_parliament_news("<p>Abstimmung wohl erst 2028</p>"))


    def test_canonical_identity_does_not_replace_actual_http_host(self):
        from url_identity import canonical_url
        request = unittest.mock.Mock(return_value=(HTML.encode(), URL, 200, "text/html"))
        detail = p.fetch_parliament_news(canonical_url(URL), request)
        self.assertEqual(request.call_args.args[0], URL)
        self.assertEqual(detail["parliament_timeline"][0]["year"], 2028)
        request.return_value = HTML.encode(), "https://www.parlament.ch/de/other", 200, "text/html"
        self.assertFalse(p.fetch_parliament_news(canonical_url(URL), request))

    def test_incomplete_detail_not_reported_as_success(self):
        source = next(s for s in fetch.SOURCE_REGISTRY if s["id"]=="ch-parlament")
        finding = fetch._finding(source,TITLE,URL,"2026-12-03T18:42:00Z",published_at="2026-12-03T07:30:00Z")
        with patch.object(fetch,"_fetch_rss_findings",return_value=([finding],source["url"],200)), patch.object(fetch,"_request",side_effect=TimeoutError):
            result=fetch.fetch_source(source,200)
        self.assertEqual(result["status"], "incomplete")
        self.assertEqual(result["diagnostics"]["detail_unavailable"], [URL])
        self.assertEqual(result["findings"][0]["source_class"], "B")
        report=archive._source_statuses({"news_discovery":{"source_runs":[result]}})[0]
        self.assertFalse(report["ok"])
        self.assertEqual(report["diagnostics"]["detail_verified"], 0)

    def test_pending_detail_and_late_candidate_do_not_become_today_news(self):
        item={"event_id":"test","headline":TITLE,"summary":"Nationalrat berät Bilaterale III.",
              "published_date":"2026-12-03","source":{"url":URL,"title":TITLE,
                "parliament_detail_status":"unavailable","class":"B"}}
        key=fresh._pending_key(item)
        queued=fresh._record_pending({},[item],set(),"2026-12-03")
        self.assertEqual(queued[key]["status"],"pending_detail")
        self.assertEqual(len(fresh._retry_candidates(queued,set(),"2026-12-04")),1)
        item["source"]["parliament_detail_status"]="verified"
        self.assertFalse(fresh._fresh(item,"2026-12-04"))
        queued=fresh._record_pending(queued,[item],set(),"2026-12-04")
        self.assertEqual(queued[key]["status"],"recovered_historical")
        self.assertFalse(fresh._retry_candidates(queued,set(),"2026-12-05"))

    def test_not_selected_yesterday_goes_to_historical_review(self):
        item={"event_id":"test","headline":TITLE,"summary":"Nationalrat berät Bilaterale III.",
              "published_date":"2026-12-03","source":{"url":URL,"title":TITLE,
                "parliament_detail_status":"verified","class":"B"}}
        key=fresh._pending_key(item)
        queued=fresh._record_pending({},[item],set(),"2026-12-03")
        self.assertEqual(queued[key]["status"],"verified_not_selected")
        self.assertEqual(len(fresh._retry_candidates(queued,set(),"2026-12-04")),1)
        self.assertFalse(fresh._fresh(item,"2026-12-04"))
        queued=fresh._record_pending(queued,[item],set(),"2026-12-04")
        self.assertEqual(queued[key]["status"],"recovered_historical")
