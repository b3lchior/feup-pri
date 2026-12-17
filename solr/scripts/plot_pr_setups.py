#!/usr/bin/env python3

import argparse
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np

TITLES = {"baseline": "Baseline", "analysis_only": "Analysis only", "improved": "Improved",
          "semantic_whole": "Semantic whole", "semantic_chunks": "Semantic chunks"}
COLORS = ["#1b9e77", "#d95f02", "#7570b3", "#e7298a", "#66a61e"]


def read_metrics(folder: Path):
    metrics = {}
    for line in open(folder / "trec_eval.txt"):
        name, query_id, value = line.split()
        metrics.setdefault(query_id, {})[name] = value
    return metrics


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Precision-recall curves of several setups side by side.")
    parser.add_argument("folders", nargs="+", type=Path)
    parser.add_argument("--out", type=Path, default=Path("results"))
    args = parser.parse_args()

    recall = np.arange(0, 1.1, 0.1)
    keys = [f"iprec_at_recall_{r:.2f}" for r in recall]

    plt.rcParams.update({"font.size": 7})
    figure, axes = plt.subplots(1, len(args.folders), figsize=(7.0, 2.7), sharey=True)

    for axis, folder in zip(axes, args.folders):
        metrics = read_metrics(folder)
        queries = sorted((q for q in metrics if q != "all"), key=int)
        for color, query_id in zip(COLORS, queries):
            axis.plot(recall, [float(metrics[query_id][k]) for k in keys],
                      drawstyle="steps-post", color=color, linewidth=1.2, label=f"Q{query_id}")
        axis.plot(recall, [float(metrics["all"][k]) for k in keys],
                  drawstyle="steps-post", color="black", linewidth=2, linestyle="--", label="Mean")
        axis.set_title(f"{TITLES.get(folder.name, folder.name)} (MAP {float(metrics['all']['map']):.3f})")
        axis.set_xlabel("Recall")
        axis.set_xlim(-0.005, 1.005)
        axis.set_ylim(-0.005, 1.005)
        axis.grid(True, linestyle="--", linewidth=0.4)

    axes[0].set_ylabel("Precision")
    handles, labels = axes[0].get_legend_handles_labels()
    figure.legend(handles, labels, loc="lower center", ncol=len(labels), frameon=False)
    figure.tight_layout(rect=(0, 0.09, 1, 1))

    args.out.mkdir(parents=True, exist_ok=True)
    figure.savefig(args.out / "precision_recall_comparison.png", dpi=300)
    figure.savefig(args.out / "precision_recall_comparison.pdf")
