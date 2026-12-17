#!/usr/bin/env python3
"""Summarise the relevance feedback evaluation: one JSON per held-out member, from evaluate_feedback.py.

Writes summary.md next to the JSON files: the metrics per member and their mean, the mean per
information need, the feedback each member gave and the films nobody judged in each run's top 30."""

import json
import sys
from pathlib import Path

SYSTEMS = {"m2": "M2", "personal": "Personal", "personal_likes": "Liked terms only",
           "personal_dislikes": "Disliked terms only", "shared": "Shared"}
METRICS = ("AP", "P@10", "R@30")


def mean(values):
    values = list(values)
    return sum(values) / len(values) if values else float("nan")


def main():
    folder = Path(sys.argv[1] if len(sys.argv) > 1 else "results/feedback")
    results = [json.loads(path.read_text(encoding="utf-8")) for path in sorted(folder.glob("*.json"))]
    if not results:
        sys.exit(f"no results in {folder}")
    systems = [s for s in SYSTEMS if all(s in r["macro_average"] for r in results)]
    header = "| " + " | ".join(SYSTEMS[s] for s in systems) + " |"
    rule = "|---" * (len(systems) + 1) + "|"
    lines = ["# Relevance feedback evaluation", "",
             f"Labels: {results[0]['qrels_mode']}. Each member is held out in turn. M2 is the improved setup "
             "without feedback; Personal adds the held-out member's votes as on the site (boosts for terms of the "
             "liked films, a penalty for reviews with terms of the disliked films), and the two runs after it keep "
             "only one of those parts; Shared boosts the films the other three members agree on (at least 3 votes, "
             "70% likes) and down-ranks the ones they agree to dislike. The held-out member's voted films are "
             "removed from every run and from the relevant films. AP is computed on the top 30, as trec_eval -M 30.",
             "", "## AP / P@10 / R@30 per held-out member", "", "| Member " + header, rule]
    for result in results:
        cells = [" / ".join(f"{result['macro_average'][s][k]:.3f}" for k in METRICS) for s in systems]
        lines.append(f"| {result['held_out']} | " + " | ".join(cells) + " |")
    cells = [" / ".join(f"{mean(r['macro_average'][s][k] for r in results):.3f}" for k in METRICS) for s in systems]
    lines.append("| **Mean** | " + " | ".join(f"**{c}**" for c in cells) + " |")

    queries = [row["query"] for row in results[0]["systems"]["m2"]]
    lines += ["", "## AP / P@10 per information need, mean over the four members", "", "| Need " + header, rule]
    for query in queries:
        cells = []
        for system in systems:
            rows = [row["metrics"] for r in results for row in r["systems"][system]
                    if row["query"] == query and row["metrics"]]
            cells.append(f"{mean(m['AP'] for m in rows):.3f} / {mean(m['P@10'] for m in rows):.2f}")
        lines.append(f"| Q{int(query)} | " + " | ".join(cells) + " |")

    lines += ["", "## Feedback used and films nobody judged", "",
              "Likes and dislikes are the held-out member's votes over the five needs. Films nobody judged count as "
              "not relevant; the counts are summed over the five needs, in the top 10 / top 30.", "",
              "| Member | Likes | Dislikes " + header, "|---|---" + rule]
    for result in results:
        used = result.get("feedback_used", {}).values()
        cells = []
        for system in systems:
            rows = result["systems"][system]
            if rows and "unjudged_top10" in rows[0]:
                cells.append(f"{sum(r['unjudged_top10'] for r in rows)} / {sum(r['unjudged_top30'] for r in rows)}")
            else:
                cells.append("n/a")
        lines.append(f"| {result['held_out']} | {sum(u['personal_likes'] for u in used)} | "
                     f"{sum(u['personal_dislikes'] for u in used)} | " + " | ".join(cells) + " |")
    (folder / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
