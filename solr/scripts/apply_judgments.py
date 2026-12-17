#!/usr/bin/env python3
"""Read the marked judging sheet and update qrels/ and judged/.

A film marked yes is added to qrels/NNNN.txt and a film marked no is removed from it (which matters only for the
labels to confirm); both are added to judged/NNNN.txt. Every decision is kept in judgements_m3_final.csv.
"""

import argparse
import csv
import re
from pathlib import Path

HEADER = re.compile(r"^### Q(\d+) · (tt\d+) · (.*)$")
ANSWER = re.compile(r"^Relevant:\s*\[(.)\]\s*yes\s*\[(.)\]\s*no", re.IGNORECASE)


def read_ids(path):
    return {line.strip() for line in open(path) if line.strip()} if path.exists() else set()


def write_ids(path, ids):
    path.write_text("".join(f"{film}\n" for film in sorted(ids)), newline="\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sheet", type=Path, default=Path("../data/judging/m3_final.md"))
    parser.add_argument("--qrels", type=Path, default=Path("qrels"))
    parser.add_argument("--judged", type=Path, default=Path("judged"))
    parser.add_argument("--record", type=Path, default=Path("judgements_m3_final.csv"))
    args = parser.parse_args()

    decisions, skipped, current = {}, [], None
    for line in open(args.sheet, encoding="utf-8"):
        header = HEADER.match(line.strip())
        if header:
            current = (int(header[1]), header[2], header[3])
            continue
        answer = ANSWER.match(line.strip())
        if answer and current:
            yes, no = (answer[i].strip().lower() == "x" for i in (1, 2))
            if yes != no:
                decisions[current[:2]] = (current[2], yes)
            else:
                skipped.append(f"Q{current[0]} {current[2]}" + (" (both boxes ticked)" if yes else ""))
            current = None

    changed = 0
    for query_id in sorted({q for q, _ in decisions}):
        qrels_path, judged_path = args.qrels / f"{query_id:04d}.txt", args.judged / f"{query_id:04d}.txt"
        relevant, judged = read_ids(qrels_path), read_ids(judged_path)
        before = set(relevant)
        for (q, film), (_, yes) in decisions.items():
            if q == query_id:
                (relevant.add if yes else relevant.discard)(film)
                judged.add(film)
        changed += len(relevant ^ before)
        write_ids(qrels_path, relevant)
        write_ids(judged_path, judged)

    known = {}
    if args.record.exists():
        with open(args.record, newline="", encoding="utf-8") as source:
            known = {(int(r["query"]), r["film_imdb_id"]): r for r in csv.DictReader(source)}
    for (q, film), (title, yes) in decisions.items():
        known[(q, film)] = {"query": q, "film_imdb_id": film, "title": title, "relevant": int(yes)}
    with open(args.record, "w", newline="", encoding="utf-8") as out:
        writer = csv.DictWriter(out, fieldnames=["query", "film_imdb_id", "title", "relevant"], lineterminator="\n")
        writer.writeheader()
        writer.writerows(known[k] for k in sorted(known))

    yes = sum(v for _, v in decisions.values())
    print(f"{len(decisions)} decisions read ({yes} relevant, {len(decisions) - yes} not); {changed} qrels lines changed.")
    if skipped:
        print(f"{len(skipped)} films not answered yet:")
        print("\n".join(f"  {s}" for s in skipped))
