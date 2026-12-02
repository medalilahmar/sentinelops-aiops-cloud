#!/usr/bin/env python3
"""Construit le dataset étiqueté à partir de l'export brut + events.csv.

- Étiquette selon l'intervalle de temps (pas selon le fichier ni les valeurs).
- Découpe par run (jamais au hasard), l'ordre temporel est conservé.
- La phase 'recovery' est exclue.

Usage :
  python3 scripts/prepare_dataset.py
  python3 scripts/prepare_dataset.py --train-runs 1-4 --val-runs 5-6 --test-runs 7-8
"""
import argparse
import csv
import os
from collections import Counter, defaultdict

META = {"timestamp", "iso_time", "label"}


def parse_runs(spec):
    """'1-4' -> {1,2,3,4} ; '1,3,5' -> {1,3,5} ; '1-2,7' -> {1,2,7}"""
    runs = set()
    for part in spec.split(","):
        part = part.strip()
        if "-" in part:
            a, b = part.split("-")
            runs.update(range(int(a), int(b) + 1))
        elif part:
            runs.add(int(part))
    return runs


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--raw", default="mlops/data/raw/session_raw.csv")
    ap.add_argument("--events", default="mlops/data/raw/events.csv")
    ap.add_argument("--outdir", default="mlops/data/processed")
    ap.add_argument("--train-runs", default="1-4")
    ap.add_argument("--val-runs", default="5-6")
    ap.add_argument("--test-runs", default="7-8")
    ap.add_argument("--max-gap", type=int, default=60,
                    help="durée max (s) de forward-fill d'une valeur manquante")
    a = ap.parse_args()

    splits = {"train": parse_runs(a.train_runs),
              "val": parse_runs(a.val_runs),
              "test": parse_runs(a.test_runs)}
    all_assigned = [r for s in splits.values() for r in s]
    if len(all_assigned) != len(set(all_assigned)):
        raise SystemExit("❌ Un même run est dans plusieurs splits.")
    split_of = {r: name for name, runs in splits.items() for r in runs}

    events = list(csv.DictReader(open(a.events)))
    raw = list(csv.DictReader(open(a.raw)))
    if not raw:
        raise SystemExit("❌ Le CSV brut est vide.")

    # colonnes de métriques ; on écarte celles qui sont vides partout
    cols = [c for c in raw[0] if c not in META]
    empty = [c for c in cols if all(r[c] == "" for r in raw)]
    cols = [c for c in cols if c not in empty]
    if empty:
        print(f"⚠ Colonnes entièrement vides, ignorées : {', '.join(empty)}")

    # 1. affecter chaque ligne à un run / une phase d'après events.csv
    by_run = defaultdict(list)
    for r in raw:
        t = int(r["timestamp"])
        for e in events:
            if int(e["start"]) <= t < int(e["end"]):
                if e["phase"] == "recovery":
                    break
                run = int(e["run_id"])
                if run not in split_of:
                    break
                by_run[run].append({
                    "timestamp": t, "run_id": run, "scenario": e["scenario"],
                    "split": split_of[run], "label": int(e["phase"] == "anomaly"),
                    **{c: r[c] for c in cols}})
                break

    # 2. forward-fill limité, à l'intérieur de chaque run seulement
    out, dropped = [], 0
    for run in sorted(by_run):
        rows = sorted(by_run[run], key=lambda x: x["timestamp"])
        last, last_t = {}, {}
        for row in rows:
            ok = True
            for c in cols:
                if row[c] != "":
                    row[c] = float(row[c])
                    last[c], last_t[c] = row[c], row["timestamp"]
                elif c in last and row["timestamp"] - last_t[c] <= a.max_gap:
                    row[c] = last[c]
                else:
                    ok = False
            if ok:
                out.append(row)
            else:
                dropped += 1

    if not out:
        raise SystemExit("❌ Aucune ligne étiquetée : vérifiez events.csv et la plage exportée.")

    # 3. écriture : un fichier global + un fichier par split
    os.makedirs(a.outdir, exist_ok=True)
    fields = ["timestamp", "run_id", "scenario", "split", "label"] + cols
    for name, subset in [("dataset", out)] + [
            (s, [r for r in out if r["split"] == s]) for s in ("train", "val", "test")]:
        path = os.path.join(a.outdir, f"{name}.csv")
        with open(path, "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=fields)
            w.writeheader()
            w.writerows(subset)
        print(f"✅ {path} ({len(subset)} lignes)")

    print(f"\nLignes écartées (valeurs manquantes) : {dropped}")
    print("Répartition (split, label) :")
    for (s, l), n in sorted(Counter((r["split"], r["label"]) for r in out).items()):
        print(f"  {s:5} label={l} : {n}")
    print("Points d'anomalie par run :",
          dict(sorted(Counter(r["run_id"] for r in out if r["label"] == 1).items())))


if __name__ == "__main__":
    main()