#!/usr/bin/env python3
"""Score every saved run against the current qrels: the M3 comparison, the ablation of the final system and its tables.

Needs only the runs (final_runs.py), qrels/, judged/ and trec_eval; Solr is not used, so it can be run again after
every round of judgements.

The final system fuses two rankings of films with reciprocal rank fusion (k = 60, top 200 of each): the improved
lexical requests, with weight 2, and the semantic search over review chunks, with weight 1. For the need that asks
for disagreement between audiences and critics (Q1), both lists keep only the films with an audience score at least
25 points above the Tomatometer, as the site's "Audience liked it more than critics" option does.

Writes results/final/<setup>/run.trec and trec_eval.txt, results/final/summary.md, results/final/rn_sequences.md and
results/final/precision_recall.png, and refreshes the trec_eval.txt (and plots and tables) of every older setup that
has a run.trec.
"""

import argparse
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np

QUERIES = range(1, 6)
GAP_QUERIES = {1}
K = 60
DEPTH = 30
NAMES = {1: "audiences liked the film although critics disliked it",
         2: "films about coping with grief and the loss of a loved one",
         3: "great acting but slow pacing",
         4: "films where the audience found the story confusing",
         5: "film set in an isolated and hostile environment"}
SIGNALS = ["collapse", "gap_boost", "gap_bf", "gap_bq", "gap_frange", "gap_rerank", "gap_boost_all", "gap_bf_all",
           "gap_bq_all", "gap_frange_all", "gap_rerank_all", "quality_kind", "quality_critic", "quality_length",
           "quality_all", "quality_bq", "quality_frange", "rating", "rating_all", "sentiment", "sentiment_all"]
LEGACY = ["baseline", "analysis_only", "improved", "bi_encoder", "cross_encoder", "cross_encoder_100",
          "semantic_whole", "semantic_chunks"]


def read_run(path):
    ranking = {q: [] for q in QUERIES}
    rows = [line.split() for line in open(path) if line.strip()]
    for query, _, film, rank, score, _ in sorted(rows, key=lambda r: (int(r[0]), -float(r[4]))):
        ranking[int(query)].append(film)
    return ranking


def write_run(path, ranking, name):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="\n") as out:
        for query_id in QUERIES:
            films = ranking[query_id][:DEPTH]
            for rank, film in enumerate(films, start=1):
                out.write(f"{query_id} Q0 {film} {rank} {len(films) + 1 - rank} {name}\n")


def fuse(first, second, first_weight, second_weight):
    fused = {}
    for query_id in QUERIES:
        scores = Counter()
        for ranking, weight in ((first, first_weight), (second, second_weight)):
            for rank, film in enumerate(ranking[query_id][:200], start=1):
                scores[film] += weight / (K + rank)
        fused[query_id] = sorted(scores, key=lambda film: (-scores[film], film))
    return fused


def on_gap_queries(normal, gapped):
    return {q: gapped[q] if q in GAP_QUERIES else normal[q] for q in QUERIES}


def with_tail(head, tail):
    return {q: head[q] + [film for film in tail[q] if film not in head[q]] for q in QUERIES}


def final_setups(c):
    lexical = on_gap_queries(c["improved"], c["improved_gap"])
    chunks = on_gap_queries(c["semantic_chunks"], c["semantic_chunks_gap"])
    whole = on_gap_queries(c["semantic_whole"], c["semantic_whole_gap"])
    reranked = on_gap_queries(with_tail(c["cross_encoder"], c["improved"]),
                              with_tail(c["cross_encoder_gap"], c["improved_gap"]))
    setups = {
        "final": ("Final: improved x2 + semantic chunks, gap filter on Q1", fuse(lexical, chunks, 2, 1)),
        "no_semantic": ("- semantic (improved, gap filter on Q1)", lexical),
        "no_gap": ("- gap filter (improved x2 + semantic chunks)", fuse(c["improved"], c["semantic_chunks"], 2, 1)),
        "no_semantic_no_gap": ("- semantic - gap filter (improved)", c["improved"]),
        "no_lexical": ("- lexical (semantic chunks, gap filter on Q1)", chunks),
        "gap_every_query": ("gap filter on every query", fuse(c["improved_gap"], c["semantic_chunks_gap"], 2, 1)),
        "equal_weights": ("weights 1 and 1 instead of 2 and 1", fuse(lexical, chunks, 1, 1)),
        "whole_reviews": ("semantic whole reviews instead of chunks", fuse(lexical, whole, 2, 1)),
        "with_cross_encoder": ("cross-encoder re-ranks the lexical top 30 first", fuse(reranked, chunks, 2, 1)),
    }
    sweep = {f"weight_{w}".replace(".", "_"): (f"lexical weight {w}", fuse(lexical, chunks, w, 1))
             for w in (1, 1.5, 2, 3, 4, 6, 10)}
    return setups, sweep


def trec_eval(binary, qrels, run, out):
    text = subprocess.run([binary, "-q", "-M", str(DEPTH), "-m", "all_trec", str(qrels), str(run)],
                          capture_output=True, text=True, check=True).stdout
    out.write_text(text, newline="\n")
    metrics = {}
    for line in text.splitlines():
        name, query, value = line.split()
        metrics.setdefault(query, {})[name] = value
    return metrics


def judged_films(folder):
    return {int(path.stem): set(path.read_text().split()) for path in sorted(folder.glob("*.txt"))}


def qrels_films(folder):
    return {int(path.stem): set(path.read_text().split()) for path in sorted(folder.glob("*.txt"))}


def not_judged(ranking, judged, depth):
    return sum(film not in judged[q] for q in QUERIES for film in ranking[q][:depth])


def row(name, metrics, ranking, judged):
    a = metrics["all"]
    return (f"| {name} | {float(a['map']):.3f} | {float(a['P_10']):.2f} | {float(a['recall_30']):.3f} | "
            f"{float(a['ndcg_cut_10']):.3f} | {not_judged(ranking, judged, 10)} | {not_judged(ranking, judged, 30)} |")


HEADER = ("| Setup | MAP | P@10 | R@30 | nDCG@10 | not judged in top 10 | in top 30 |\n"
          "|---|---|---|---|---|---|---|")


def per_query(title, metric, entries):
    lines = [f"| {title} | " + " | ".join(f"Q{q}" for q in QUERIES) + " | mean |", "|---|" + "---|" * 6]
    for name, metrics in entries:
        values = [float(metrics[str(q)][metric]) for q in QUERIES]
        lines.append(f"| {name} | " + " | ".join(f"{v:.3f}" for v in values) + f" | {float(metrics['all'][metric]):.3f} |")
    return "\n".join(lines)


def sequences(entries, relevant, judged):
    lines = ["# R/N sequences of the top 10 films", "",
             "R relevant, N not relevant, ? not judged yet (counted as not relevant by trec_eval).", ""]
    for q in QUERIES:
        lines += [f"## Q{q}: {NAMES[q]}", "", "| Setup | Top 10 | P@10 |", "|---|---|---|"]
        for name, ranking in entries:
            marks = "".join("R" if f in relevant[q] else "N" if f in judged[q] else "?" for f in ranking[q][:10])
            lines.append(f"| {name} | `{marks}` | {marks.count('R') / 10:.1f} |")
        lines.append("")
    return "\n".join(lines)


def plot(entries, out):
    recall = np.arange(0, 1.1, 0.1)
    keys = [f"iprec_at_recall_{r:.2f}" for r in recall]
    plt.rcParams.update({"font.size": 7})
    figure, axes = plt.subplots(2, 3, figsize=(7.0, 4.6), sharex=True, sharey=True)
    for axis, query in zip(axes.flat, ["all"] + [str(q) for q in QUERIES]):
        for name, metrics in entries:
            # the final system differs from the fusion only on Q1, so the fusion is dashed and drawn on top
            final, fusion = name.startswith("Final"), name.startswith("Fusion")
            axis.plot(recall, [float(metrics[query][k]) for k in keys], drawstyle="steps-post",
                      linewidth=2.4 if final else 1.1, linestyle="--" if fusion else "-",
                      zorder=3 if fusion else 2, label=name)
        axis.set_title("Mean over the five needs" if query == "all" else f"Q{query}")
        axis.set_xlim(-0.005, 1.005)
        axis.set_ylim(-0.005, 1.005)
        axis.grid(True, linestyle="--", linewidth=0.4)
    for axis in axes[1]:
        axis.set_xlabel("Recall")
    for axis in axes[:, 0]:
        axis.set_ylabel("Interpolated precision")
    handles, labels = axes[0, 0].get_legend_handles_labels()
    figure.legend(handles, labels, loc="lower center", ncol=3, frameon=False)
    figure.tight_layout(rect=(0, 0.08, 1, 1))
    figure.savefig(out / "precision_recall.png", dpi=300)
    figure.savefig(out / "precision_recall.pdf")
    plt.close(figure)


def refresh_legacy(args, qrels_trec, results):
    scripts = Path(__file__).resolve().parent
    for name in LEGACY + SIGNALS:
        folder = results / name
        if not (folder / "run.trec").exists():
            continue
        metrics_text = subprocess.run([args.trec_eval, "-q", "-m", "all_trec", str(qrels_trec), str(folder / "run.trec")],
                                      capture_output=True, text=True, check=True).stdout
        (folder / "trec_eval.txt").write_text(metrics_text, newline="\n")
        if (folder / "precision_recall.png").exists():
            subprocess.run([sys.executable, scripts / "plot_pr.py", "--out", str(folder)], input=metrics_text,
                           text=True, check=True)
    quiet = {"stdout": subprocess.DEVNULL, "check": True}
    subprocess.run([sys.executable, scripts / "compare.py"] + [str(results / s) for s in LEGACY[:6]], **quiet)
    subprocess.run([sys.executable, scripts / "compare.py", str(results / "improved"), str(results / "semantic_whole"),
                    str(results / "semantic_chunks"), "--out", str(results / "semantic")], **quiet)
    subprocess.run([sys.executable, scripts / "plot_pr_setups.py", str(results / "baseline"),
                    str(results / "analysis_only"), str(results / "improved")], **quiet)
    subprocess.run([sys.executable, scripts / "plot_pr_setups.py", str(results / "improved"),
                    str(results / "semantic_whole"), str(results / "semantic_chunks"), "--out", str(results / "semantic")],
                   **quiet)
    (results / "qrels.trec").write_text(qrels_trec.read_text(), newline="\n")
    summary = subprocess.run([sys.executable, scripts / "summarize.py"] + [str(results / s) for s in SIGNALS]
                             + ["--judged", str(args.judged)], capture_output=True, text=True, check=True).stdout
    (results / "m3_summary.md").write_text(summary, newline="\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--results", type=Path, default=Path("results"))
    parser.add_argument("--qrels", type=Path, default=Path("qrels"))
    parser.add_argument("--judged", type=Path, default=Path("judged"))
    parser.add_argument("--trec-eval", default="trec_eval/trec_eval")
    args = parser.parse_args()

    results, final = args.results, args.results / "final"
    relevant, judged = qrels_films(args.qrels), judged_films(args.judged)
    components = {path.stem: read_run(path) for path in sorted((final / "components").glob("*.trec"))}
    setups, sweep = final_setups(components)

    with tempfile.TemporaryDirectory() as tmp:
        qrels_trec = Path(tmp) / "qrels.trec"
        qrels_trec.write_text("".join(f"{q} 0 {film} 1\n" for q in QUERIES for film in sorted(relevant[q])))
        refresh_legacy(args, qrels_trec, results)

        scored = {}
        for group, entries in (("", setups), ("sweep/", sweep)):
            for name, (label, ranking) in entries.items():
                folder = final / f"{group}{name}"
                write_run(folder / "run.trec", ranking, name)
                scored[f"{group}{name}"] = (label, read_run(folder / "run.trec"),
                                            trec_eval(args.trec_eval, qrels_trec, folder / "run.trec", folder / "trec_eval.txt"))
        for name in LEGACY + SIGNALS:
            if (results / name / "run.trec").exists():
                metrics = trec_eval(args.trec_eval, qrels_trec, results / name / "run.trec", Path(tmp) / "out.txt")
                scored[name] = (name, read_run(results / name / "run.trec"), metrics)

    def table(names):
        return "\n".join([HEADER] + [row(scored[n][0], scored[n][2], scored[n][1], judged) for n in names])

    main = ["baseline", "analysis_only", "improved", "bi_encoder", "cross_encoder", "cross_encoder_100",
            "semantic_whole", "semantic_chunks", "no_gap", "final"]
    labels = {"baseline": "Baseline (M2)", "analysis_only": "Analysis only (M2)", "improved": "Improved (M2)",
              "bi_encoder": "Bi-encoder re-ranking", "cross_encoder": "Cross-encoder re-ranking",
              "cross_encoder_100": "Cross-encoder re-ranking, 100 films", "semantic_whole": "Semantic, whole reviews",
              "semantic_chunks": "Semantic, review chunks", "no_gap": "Fusion: improved x2 + semantic chunks",
              "final": "Final: fusion + gap filter on Q1"}
    for name, label in labels.items():
        scored[name] = (label,) + scored[name][1:]
    counts = [len(relevant[q]) for q in QUERIES]
    report = [
        "# M3 evaluation", "",
        f"Generated by `scripts/final_eval.py` from the saved runs. Top {DEPTH} films per need; "
        f"{sum(counts)} relevant films ({', '.join(map(str, counts))} for Q1-Q5). "
        "Films that are not judged count as not relevant, so a setup with many of them is underestimated.", "",
        "## All setups", "", table(main), "",
        "## Ablation of the final system", "", table(["final", "no_semantic", "no_gap", "no_semantic_no_gap", "no_lexical"]), "",
        "## Variants of the final system", "",
        table(["final", "gap_every_query", "equal_weights", "whole_reviews", "with_cross_encoder"]), "",
        "## Weight of the lexical list (semantic list weight 1)", "", table([f"sweep/{n}" for n in sweep]), "",
        "## Document signals (Tiago's runs on the signals core, scored again)", "",
        table([n for n in SIGNALS if n in scored]), "",
        "## Average precision per need", "", per_query("AP", "map", [scored[n][::2] for n in main]), "",
        "## Precision at 10 per need", "", per_query("P@10", "P_10", [scored[n][::2] for n in main]), "",
    ]
    (final / "summary.md").write_text("\n".join(report), newline="\n")
    rn = [(scored[n][0], scored[n][1]) for n in ["baseline", "improved", "cross_encoder", "semantic_chunks", "no_gap", "final"]]
    (final / "rn_sequences.md").write_text(sequences(rn, relevant, judged), newline="\n")
    plot([(scored[n][0], scored[n][2]) for n in ["baseline", "improved", "cross_encoder", "semantic_chunks", "no_gap", "final"]], final)
    print("\n".join(report[:16]))
