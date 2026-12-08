#!/usr/bin/env python3
"""Create an explicit private v3.8 release manifest or convert it to game data."""
import argparse
from collections import defaultdict
from datetime import date
from hashlib import sha256
import json
from pathlib import Path
import re

FORMATS = {"was_steht_wirklich_drin": "was_steht_wirklich_drin",
           "mythos_oder_fakt": "mythos_oder_fakt",
           "schaetzfrage": "schaetzfrage", "zuordnung": "matching"}
ID = re.compile(r"[A-Z0-9_-]+\Z")
DIFFICULTIES = {"leicht", "mittel", "schwer"}

def iso(value):
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        raise ValueError("Freigabedaten müssen YYYY-MM-DD sein.")
    return date.fromisoformat(value).isoformat()

def digest(path):
    return sha256(path.read_bytes()).hexdigest()

def read_questions(path):
    data = json.loads(path.read_text(encoding="utf-8"))
    if (data.get("version") != "3.8" or data.get("total_questions") != 1214
            or len(data.get("questions", [])) != 1214):
        raise ValueError("Nicht der vollständige Fragenpool v3.8.")
    q = data["questions"]
    ids = [row["id"] for row in q]
    if len(ids) != len(set(ids)) or any(not isinstance(x, str) or not ID.fullmatch(x) for x in ids):
        raise ValueError("Ungültige oder doppelte Frage-ID.")
    return q

def build_schedule(questions, tranches):
    # Deterministic proportional sampling by dossier, format and difficulty.
    # For each tranche, take the floor of each group's share of the remaining
    # pool, then allocate spare slots by largest integer remainder.
    # SHA-256 of the immutable question ID breaks ordering bias within groups.
    if not tranches or sum(n for _, n in tranches) != len(questions):
        raise ValueError("Die Freigabetranchen müssen alle Fragen genau einmal umfassen.")
    dates = [iso(d) for d, _ in tranches]
    if dates != sorted(set(dates)) or any(n <= 0 for _, n in tranches):
        raise ValueError("Freigabetranchen benötigen positive Anzahlen und aufsteigende, eindeutige Daten.")
    group = defaultdict(list)
    for q in questions:
        group[(q["dossier"], q["format"], q["schwierigkeit"])].append(q["id"])
    for values in group.values():
        values.sort(key=lambda qid: sha256(("v3.8:" + qid).encode()).hexdigest())
    slots = {}
    for when, count in tranches:
        total = sum(map(len, group.values()))
        allocation = {key: divmod(count * len(values), total) for key, values in group.items() if values}
        extra = count - sum(n for n, _ in allocation.values())
        extras = set(sorted(allocation, key=lambda key: (-allocation[key][1], key))[:extra])
        for key, (base, _) in sorted(allocation.items()):
            n = base + (key in extras)
            if n > len(group[key]):
                raise ValueError("Interner Fehler bei der Trancheneinteilung.")
            for qid in group[key][:n]:
                slots[qid] = when
            del group[key][:n]
    if len(slots) != len(questions):
        raise ValueError("Unvollständige Trancheneinteilung.")
    return slots

def convert(questions, slots):
    if not isinstance(slots, dict) or set(slots) != {q["id"] for q in questions}:
        raise ValueError("Der Freigabeplan muss genau die IDs im Fragenpool enthalten.")
    for q in questions:
        qid, fmt = q["id"], q["format"]
        if fmt not in FORMATS or q["schwierigkeit"] not in DIFFICULTIES:
            raise ValueError(f"{qid}: Unbekanntes Frageformat oder Schwierigkeit.")
        for name in ("frage", "dossier", "erklaerung", "referenz"):
            if not isinstance(q[name], str) or not q[name].strip():
                raise ValueError(f"{qid}: {name} fehlt.")
        row = dict(id=qid, gueltig_ab=iso(slots[qid]), dossier=q["dossier"],
                   themenfeld=q["querschnitt"], fragetyp=FORMATS[fmt],
                   schwierigkeit=q["schwierigkeit"], frage=q["frage"],
                   erklaerung=q["erklaerung"], tooltip=q["tooltip"],
                   originaldokument_rechtsakt="Paket Schweiz–EU",
                   genaue_vertragsstelle=q["referenz"], pool_version="3.8")
        if fmt == "zuordnung":
            if "options" in q or "correct_option" in q or "pairs" not in q:
                raise ValueError(f"{qid}: Unerwartete Daten für Zuordnungsfrage.")
            row["pairs"] = q["pairs"]
        else:
            answer, opts = q["correct_option"], q["options"]
            if ("pairs" in q or not isinstance(opts, list)
                    or len(opts) != (2 if fmt == "mythos_oder_fakt" else 4)
                    or type(answer) is not int or not 0 <= answer < len(opts)):
                raise ValueError(f"{qid}: Ungültige Auswahlfrage.")
            row.update(optionen=opts, korrekte_option=answer, richtige_antwort=opts[answer])
        yield row

def write_new(path, data):
    with path.open("x", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
        f.write("\n")

def main():
    p = argparse.ArgumentParser(description=__doc__)
    commands = p.add_subparsers(dest="mode",required=True)
    plan=commands.add_parser("plan")
    plan.add_argument("source",type=Path)
    plan.add_argument("manifest",type=Path)
    plan.add_argument("--tranche",action="append",required=True,metavar="YYYY-MM-DD:ANZAHL")
    prepare=commands.add_parser("prepare")
    prepare.add_argument("source",type=Path)
    prepare.add_argument("manifest",type=Path)
    prepare.add_argument("private_pool",type=Path)
    args=p.parse_args()
    sources=read_questions(args.source)
    if args.mode=="plan":
        tranches=[(d,int(n)) for d,n in (x.split(":") for x in args.tranche)]
        allocations=build_schedule(sources,tranches)
        write_new(args.manifest,{"pool_sha256":digest(args.source),"tranches":tranches,"questions":allocations})
    else:
        schedule=json.loads(args.manifest.read_text(encoding="utf-8"))
        if schedule["pool_sha256"]!=digest(args.source):
            raise ValueError("Der Freigabeplan gehört zu einem anderen Fragenpool.")
        allocations=schedule["questions"]
        tranches=schedule["tranches"]
        if sorted((d,sum(v==d for v in allocations.values())) for d in set(allocations.values()))!=[(d,n) for d,n in tranches]:
            raise ValueError("Freigabeplan und Tranchensummen stimmen nicht überein.")
        write_new(args.private_pool,list(convert(sources,allocations)))

if __name__=="__main__":
    try:
        main()
    except (ValueError, OSError, KeyError, TypeError) as err:
        raise SystemExit(f"Bilateralis v3.8: {err}")
