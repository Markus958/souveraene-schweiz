#!/usr/bin/env python3
"""Validate a Bilateralis question pool and emit only released questions."""
import argparse
import json
import re
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

PUBLIC_POOL = Path("bilateralis/Quiz/quiz_fragen.json")

def validate(rows):
    if not isinstance(rows, list) or not rows:
        raise ValueError("Erwartet wird eine nicht leere Liste von Fragen.")
    seen = set()
    for position, row in enumerate(rows, 1):
        if not isinstance(row, dict):
            raise ValueError(f"Zeile {position}: kein Frageobjekt.")
        qid = row.get("id")
        if not isinstance(qid, str) or not qid.strip() or qid in seen:
            raise ValueError(f"Zeile {position}: fehlende oder doppelte ID {qid!r}.")
        seen.add(qid)
        for name in ("frage", "originaldokument_rechtsakt", "genaue_vertragsstelle"):
            if not isinstance(row.get(name), str) or not row[name].strip():
                raise ValueError(f"{qid}: {name} fehlt.")
        day = row.get("gueltig_ab")
        if not isinstance(day, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day):
            raise ValueError(f"{qid}: gueltig_ab muss YYYY-MM-DD sein.")
        date.fromisoformat(day)
        if "pairs" in row:
            pairs = row["pairs"]
            if (row.get("fragetyp") != "matching" or not isinstance(pairs, list)
                    or not 2 <= len(pairs) <= 8
                    or any(not isinstance(p, dict) or set(p) != {"left", "right"}
                           or any(not isinstance(s, str) or not s.strip() for s in p.values())
                           for p in pairs)
                    or len({p["left"] for p in pairs}) != len(pairs)
                    or len({p["right"] for p in pairs}) < 2
                    or any(k in row for k in ("optionen", "korrekte_option", "richtige_antwort"))):
                raise ValueError(f"{qid}: ungültige Zuordnungsfrage.")
            continue
        choices, answer = row.get("optionen"), row.get("korrekte_option")
        if (not isinstance(choices, list) or len(choices) < 2
                or any(not isinstance(choice, str) or not choice.strip() for choice in choices)
                or type(answer) is not int or not 0 <= answer < len(choices)):
            raise ValueError(f"{qid}: ungültige Optionen oder Antwortposition.")
        if row.get("richtige_antwort") != choices[answer]:
            raise ValueError(f"{qid}: richtige_antwort passt nicht zur Antwortposition.")
    return rows

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", nargs="?", type=Path, default=PUBLIC_POOL)
    parser.add_argument("--output", type=Path, help="Create a filtered public export. Without this, only validate.")
    args = parser.parse_args()
    today = datetime.now(ZoneInfo("Europe/Zurich")).date().isoformat()
    rows = validate(json.loads(args.source.read_text(encoding="utf-8")))
    due = [row for row in rows if row["gueltig_ab"] <= today]
    if not due:
        raise ValueError("Keine freigegebene Frage; Veröffentlichung abgebrochen.")
    if args.output:
        if args.source.resolve() == args.output.resolve():
            raise ValueError("Private Quelle und öffentliche Ausgabedatei müssen verschieden sein.")
        args.output.write_text(json.dumps(due, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    elif len(due) != len(rows):
        raise ValueError(f"Öffentliche Datei enthält {len(rows) - len(due)} künftige Fragen.")
    print(f"Bilateralis: {len(due)} freigegeben, {len(rows) - len(due)} zurückgehalten (Stichtag {today}).")

if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError) as err:
        raise SystemExit(f"Bilateralis: {err}")
