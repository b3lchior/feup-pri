#!/usr/bin/env python3
"""Table of the M3 setups: the metrics of the proposal and how many retrieved films are not judged.

Films that are not judged count as not relevant, so a setup with many of them is underestimated.
"""

import argparse
from pathlib import Path

METRICS = [("map", "MAP"), ("P_10", "P@10"), ("recall_30", "R@30"), ("ndcg_cut_10", "NDCG@10")]


def read_metrics(folder):
    metrics = {}
    for line in open(folder / "trec_eval.txt"):
        name, query, value = line.split()
        if name in dict(METRICS):
            metrics.setdefault(query, {})[name] = float(value)
    return metrics


def read_run(folder):
    run = {}
    for line in open(folder / "run.trec"):
        query, _, film, *_ = line.split()
        run.setdefault(query, []).append(film)
    return run


def count_not_judged(run, judged, depth):
    return sum(film not in judged[query] for query, films in run.items() for film in films[:depth])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("folders", nargs="+", type=Path)
    parser.add_argument("--judged", type=Path, default=Path("judged"),
                        help="folder with the ids of every film judged for each query, relevant or not")
    args = parser.parse_args()

    judged = {str(int(f.stem)): set(f.read_text().split()) for f in sorted(args.judged.glob("*.txt"))}
    queries = sorted(judged, key=int)
    results = {folder.name: read_metrics(folder) for folder in args.folders}

    print("| Setup | " + " | ".join(label for _, label in METRICS) + " | not judged in top 10 | in top 30 |")
    print("|---|" + "---|" * (len(METRICS) + 2))
    for folder in args.folders:
        run = read_run(folder)
        values = " | ".join(f"{results[folder.name]['all'][name]:.3f}" for name, _ in METRICS)
        print(f"| {folder.name} | {values} | {count_not_judged(run, judged, 10)} | {count_not_judged(run, judged, 30)} |")

    for metric, label in (("map", "AP"), ("P_10", "P@10")):
        print(f"\n| {label} | " + " | ".join(f"Q{q}" for q in queries) + " |")
        print("|---|" + "---|" * len(queries))
        for name, metrics in results.items():
            print(f"| {name} | " + " | ".join(f"{metrics[q][metric]:.3f}" for q in queries) + " |")
