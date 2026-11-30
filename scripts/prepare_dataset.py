#!/usr/bin/env python3
"""Prepare dataset: merge normal + anomaly, split train/val/test."""
import argparse
import csv
import os
import random
from collections import Counter


def load_csv(path):
    with open(path) as f:
        return list(csv.DictReader(f))


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--normal", required=True)
    p.add_argument("--anomaly", required=True)
    p.add_argument("--outdir", required=True)
    p.add_argument("--train", type=float, default=0.7)
    p.add_argument("--val", type=float, default=0.15)
    p.add_argument("--test", type=float, default=0.15)
    p.add_argument("--seed", type=int, default=42)
    args = p.parse_args()

    random.seed(args.seed)
    os.makedirs(args.outdir, exist_ok=True)

    normal = load_csv(args.normal)
    anomaly = load_csv(args.anomaly)
    print(f"Normal:  {len(normal)} rows")
    print(f"Anomaly: {len(anomaly)} rows")

    all_rows = normal + anomaly
    random.shuffle(all_rows)
    print(f"Total:   {len(all_rows)} rows")
    print(f"Labels:  {Counter(r['label'] for r in all_rows)}")

    n = len(all_rows)
    n_train = int(n * args.train)
    n_val = int(n * args.val)
    train = all_rows[:n_train]
    val = all_rows[n_train:n_train + n_val]
    test = all_rows[n_train + n_val:]
    print(f"Split:   train={len(train)}, val={len(val)}, test={len(test)}")

    fieldnames = list(all_rows[0].keys())
    for split_name, rows in [("train", train), ("val", val), ("test", test)]:
        path = os.path.join(args.outdir, f"{split_name}.csv")
        with open(path, "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=fieldnames)
            w.writeheader()
            w.writerows(rows)
        print(f"✅ {path} ({len(rows)} rows)")


if __name__ == "__main__":
    main()
