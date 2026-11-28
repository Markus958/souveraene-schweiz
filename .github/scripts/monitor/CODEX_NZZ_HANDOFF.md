# Codex NZZ → Daily Run

Codex is the only automatic reader of the subscribed NZZ PDF. The GitHub Full Run now calls Daily Run directly. The former GitHub E-Paper workflow remains in the repository for history, but has no automatic caller.

For each fully reviewed issue, Codex writes one UTF-8 JSON file to `data/monitor/reports/epaper/YYYY-MM-DD-nzz.json` or `YYYY-MM-DD-nzzas.json` on `main`. The date is the printed issue date, including a Sunday issue available on Saturday evening. Commit the complete **shareable analysis** for every candidate above 5.0: metadata, original headline, own short summary, eight raw scores, rationale, political angle, risk note and primary-source links. Never commit the PDF, article text, credentials, session cookies or unapproved X/Instagram drafts.

Required shape:

```json
{
  "schema_version": 1,
  "origin": "codex_nzz_scout",
  "date": "2026-11-29",
  "edition": "nzzas",
  "generated_at": "2026-11-28T21:30:00+01:00",
  "post_candidates": [
    {
      "title": "Originalüberschrift",
      "section": "Wirtschaft",
      "page": 36,
      "page_end": 37,
      "author": "Autorin oder Autor, falls bekannt",
      "summary": "Kurze eigene Zusammenfassung ohne geschützte Textpassagen.",
      "rationale": "Kurze Begründung des Scores.",
      "political_angle": "Sachlich formulierter politischer Ansatz.",
      "risk_note": "Offene Belege und mögliche Fehlinterpretationen.",
      "primary_sources": [{"title": "Originalstudie", "url": "https://example.org/studie"}],
      "raw_scores": [5, 5, 5, 5, 5, 5, 4, 3],
      "post_potential": 9.3
    }
  ]
}
```

`post_candidates` contains **all** articles with score strictly greater than 5.0, not just draft candidates. `raw_scores` has eight integers from 0 to 5, in the order defined by the Codex Scout scoring rules. `post_potential` equals their sum divided by four and rounded to one decimal with half up rounding. `page` is the printed page number. A zero-candidate report is valid only after the issue was fully read.

The Daily Run validates date, edition, fields, duplicate titles/pages and score arithmetic. A malformed handoff fails the run rather than silently replacing Codex editorial judgment. It converts the entries to the existing E-Paper candidate shape and merges them with the public news stream. Existing RSS and other Daily Run sources remain active. The public monitor displays the one-decimal Codex score and the shareable reasoning in the article detail. Its existing integer score remains for legacy ranking; `post_potential_exact` preserves the exact value in the report JSON. Draft text stays in the private Codex report until the user approves it.

Codex should commit the handoff only after the complete article inventory and source checks. It should check whether the issue file already exists and update it only for a substantive correction. If GitHub is unavailable, it must still produce the local report and say that the Daily handoff failed. No Publer step belongs to this handoff.
