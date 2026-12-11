#!/usr/bin/env python3

import argparse
import csv
from pathlib import Path


def agreement(rows, group):
    both = sum(1 for row in rows if row["relevant"] == "1" and row["film"] in group)
    group_only = sum(1 for row in rows if row["relevant"] == "0" and row["film"] in group)
    llm_only = sum(1 for row in rows if row["relevant"] == "1" and row["film"] not in group)
    neither = len(rows) - both - group_only - llm_only
    total = len(rows)
    observed = (both + neither) / total
    expected = ((both + group_only) * (both + llm_only) + (llm_only + neither) * (group_only + neither)) / total ** 2
    return [total, both, group_only, llm_only, neither, f"{observed:.3f}", f"{(observed - expected) / (1 - expected):.3f}"]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Compare blind LLM judgments with the group's judgments of the same films.")
    parser.add_argument("--blind", type=Path, default=Path("qrels_llm/blind"))
    parser.add_argument("--llm", type=Path, default=Path("qrels_llm"))
    parser.add_argument("--qrels", type=Path, default=Path("qrels"))
    parser.add_argument("--out", type=Path, default=Path("results/voting/agreement.tsv"))
    args = parser.parse_args()

    table = [["need", "judge", "films", "both relevant", "group only", "LLM only", "neither", "agreement", "kappa"]]
    for path in sorted(args.blind.glob("*.tsv")):
        listed = {line.strip() for line in open(args.qrels / f"{path.stem}.txt") if line.strip()}
        added = {row["film"] for row in csv.DictReader(open(args.llm / f"{path.stem}.tsv"), delimiter="\t") if row["relevant"] == "1"}
        group = listed - added
        rows = [row for row in csv.DictReader(open(path), delimiter="\t") if row["seen"] == "0"]
        table.append([f"Q{int(path.stem)}", rows[0]["judge"]] + agreement(rows, group))
        for row in rows:
            if (row["relevant"] == "1") != (row["film"] in group):
                side = "LLM only" if row["relevant"] == "1" else "group only"
                print(f"Q{int(path.stem)} {side}: {row['title']} - {row['reason']}")

    args.out.parent.mkdir(parents=True, exist_ok=True)
    with open(args.out, "w") as out:
        csv.writer(out, delimiter="\t", lineterminator="\n").writerows(table)
    for row in table:
        print("".join(str(cell).ljust(15) for cell in row))
