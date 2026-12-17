#!/usr/bin/env python3
"""Draw the M3 figures of the report from the saved runs, offline.

Scores every run with trec_eval and the labels in qrels/, as final_eval.py does, and writes PDF figures to
../documents/m3/latex/figs/ (add --png to also write PNG previews):

  m3_comparison.pdf   MAP, P@10 and nDCG@10 of every setup, coloured by the idea it tests
  m3_ablation.pdf     AP and P@10 per need as the gap filter and semantic search are added to the improved setup
  m3_rn.pdf           relevant (R) or not (N) for the first ten films of the main setups
  m3_sweep.pdf        MAP and P@10 by the weight of the lexical list in fusion
  m3_variants.pdf     the other variants of the final system
  m3_feedback.pdf     relevance feedback, mean over the four held-out members (results/feedback/)
  m3_signals.pdf      the document-signal setups

Colours: one per idea, the same in every figure (checked for colour-vision deficiencies on adjacent pairs).
"""

import argparse
import json
import sys
import tempfile
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.patches import Patch, Rectangle  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
from final_eval import QUERIES, qrels_films, read_run, trec_eval  # noqa: E402

BLUE, ORANGE, AQUA, YELLOW, MAGENTA = "#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac"
OLD, EMPTY = "#c8c8c8", "#ececec"
INK, INK2, GRID, AXIS = "#191919", "#666666", "#e7e7e7", "#c2c2c2"
TEXT_WIDTH, COLUMN_WIDTH = 7.0, 3.33  # inches, ACM sigconf

FAMILIES = [("Lexical (M2)", OLD), ("Neural re-ranking", ORANGE), ("Semantic search", AQUA),
            ("Gap filter", YELLOW), ("Fusion (final system)", BLUE)]

# label, run folder under results/, colour; top to bottom, grouped by idea
COMPARISON = [
    ("Final: fusion + gap filter on Q1", "final/final", BLUE),
    ("Fusion: improved + semantic chunks", "final/no_gap", BLUE),
    ("Improved + gap filter on Q1", "final/no_semantic", YELLOW),
    ("Semantic chunks + gap filter on Q1", "final/no_lexical", AQUA),
    ("Semantic, review chunks", "semantic_chunks", AQUA),
    ("Semantic, whole reviews", "semantic_whole", AQUA),
    ("Cross-encoder, 100 films", "cross_encoder_100", ORANGE),
    ("Cross-encoder re-ranking", "cross_encoder", ORANGE),
    ("Bi-encoder re-ranking", "bi_encoder", ORANGE),
    ("Improved", "improved", OLD),
    ("Analysis only", "analysis_only", OLD),
    ("Baseline", "baseline", OLD),
]
ABLATION = [("Improved", "improved", OLD), ("+ gap filter on Q1", "final/no_semantic", YELLOW),
            ("+ semantic search", "final/no_gap", AQUA), ("Final (both)", "final/final", BLUE)]
RN = [("Baseline", "baseline"), ("Improved", "improved"), ("Cross-encoder", "cross_encoder"),
      ("Semantic chunks", "semantic_chunks"), ("Fusion", "final/no_gap"), ("Final", "final/final")]
NEEDS = {1: "Q1 disagreement", 2: "Q2 grief and loss", 3: "Q3 acting, pacing",
         4: "Q4 confusing story", 5: "Q5 hostile setting"}
SWEEP = [(1, "weight_1"), (1.5, "weight_1_5"), (2, "weight_2"), (3, "weight_3"), (4, "weight_4"),
         (6, "weight_6"), (10, "weight_10")]
VARIANTS = [("Final (weights 2:1, chunks)", "final/final", BLUE),
            ("Equal weights (1:1)", "final/equal_weights", OLD),
            ("Whole reviews, not chunks", "final/whole_reviews", OLD),
            ("Cross-encoder first", "final/with_cross_encoder", OLD),
            ("Gap filter on every need*", "final/gap_every_query", OLD)]
SIGNALS = [("Gap: multiplicative boost", "gap_boost"), ("Gap: additive (bf)", "gap_bf"),
           ("Gap: boost query (bq)", "gap_bq"), ("Gap: filter (frange)", "gap_frange"),
           ("Gap: re-ranking", "gap_rerank"), ("Gap, every need: boost", "gap_boost_all"),
           ("Gap, every need: bf", "gap_bf_all"), ("Gap, every need: bq", "gap_bq_all"),
           ("Gap, every need: filter*", "gap_frange_all"), ("Gap, every need: re-ranking", "gap_rerank_all"),
           ("Quality: full text", "quality_kind"), ("Quality: top critic", "quality_critic"),
           ("Quality: length", "quality_length"), ("Quality: the three", "quality_all"),
           ("Quality: the three, bq and bf", "quality_bq"), ("Quality: at least 50 words", "quality_frange"),
           ("Rating", "rating"), ("Rating, every need", "rating_all"),
           ("Sentiment", "sentiment"), ("Sentiment, every need", "sentiment_all")]
FEEDBACK = [("No feedback", "m2", OLD), ("Personal feedback (site)", "personal", MAGENTA),
            ("Liked-term boosts only", "personal_likes", MAGENTA),
            ("Disliked-term penalty only", "personal_dislikes", MAGENTA),
            ("Shared consensus of the others", "shared", MAGENTA)]


def style():
    plt.rcParams.update({
        "font.family": "DejaVu Sans", "font.size": 7, "axes.titlesize": 7.5, "axes.titleweight": "bold",
        "axes.titlecolor": INK, "axes.labelcolor": INK2, "axes.edgecolor": AXIS, "axes.linewidth": 0.6,
        "xtick.color": INK2, "ytick.color": INK2, "xtick.labelcolor": INK2, "ytick.labelcolor": INK,
        "xtick.major.width": 0.6, "ytick.major.width": 0, "xtick.major.size": 2.5, "ytick.major.size": 0,
        "legend.frameon": False, "legend.fontsize": 7, "pdf.fonttype": 42, "savefig.dpi": 300,
    })


def clean(ax, grid_axis="x"):
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    ax.spines["left" if grid_axis == "x" else "bottom"].set_color(AXIS)
    ax.spines["bottom" if grid_axis == "x" else "left"].set_visible(False)
    ax.grid(axis=grid_axis, color=GRID, linewidth=0.6)
    ax.set_axisbelow(True)


def hbars(ax, labels, values, colours, xmax, fmt, reference=None):
    y = range(len(labels))
    ax.barh(y, values, height=0.68, color=colours, edgecolor="white", linewidth=1)
    for i, v in zip(y, values):
        ax.text(v + xmax * 0.012, i, fmt.format(v), va="center", ha="left", fontsize=6.3, color=INK, zorder=5,
                bbox=dict(boxstyle="square,pad=0.06", facecolor="white", edgecolor="none"))
    if reference is not None:
        ax.axvline(reference, color=INK2, linewidth=0.6, zorder=3)
    ax.set_yticks(list(y), labels)
    ax.set_ylim(len(labels) - 0.5, -0.5)
    ax.set_xlim(0, xmax)
    clean(ax)


def save(fig, out, name, png):
    fig.savefig(out / f"{name}.pdf", bbox_inches="tight", pad_inches=0.02)
    if png:
        fig.savefig(png / f"{name}.png", bbox_inches="tight", pad_inches=0.02)
    plt.close(fig)


def comparison(score, out, png):
    labels = [c[0] for c in COMPARISON]
    colours = [c[2] for c in COMPARISON]
    fig, axes = plt.subplots(1, 3, figsize=(TEXT_WIDTH, 2.75), sharey=True,
                             gridspec_kw={"width_ratios": [1.15, 1, 1], "wspace": 0.12})
    for ax, (metric, title, xmax, fmt) in zip(axes, [("map", "MAP", 0.36, "{:.3f}"), ("P_10", "P@10", 0.88, "{:.2f}"),
                                                    ("ndcg_cut_10", "nDCG@10", 0.88, "{:.3f}")]):
        values = [score(c[1], metric) for c in COMPARISON]
        hbars(ax, labels, values, colours, xmax, fmt, reference=score("improved", metric))
        ax.set_title(title, loc="left")
    axes[0].text(score("improved", "map"), -0.95, "improved", fontsize=6, color=INK2, ha="center", va="bottom")
    fig.legend(handles=[Patch(color=c, label=l) for l, c in FAMILIES], loc="upper center", ncol=5,
               bbox_to_anchor=(0.55, 1.07), handlelength=1, handleheight=0.9, columnspacing=1.4)
    save(fig, out, "m3_comparison", png)


def ablation(score, out, png):
    fig, axes = plt.subplots(1, 2, figsize=(TEXT_WIDTH, 2.05), gridspec_kw={"wspace": 0.14})
    groups = [str(q) for q in QUERIES] + ["all"]
    width = 0.2
    for ax, (metric, title, fmt) in zip(axes, [("map", "Average precision (all: MAP)", "{:.3f}"),
                                               ("P_10", "Precision at 10 (all: mean)", "{:.2f}")]):
        for k, (label, run, colour) in enumerate(ABLATION):
            values = [score(run, metric, q) for q in groups]
            xs = [g + (k - 1.5) * width for g in range(len(groups))]
            ax.bar(xs, values, width=width, color=colour, edgecolor="white", linewidth=1, label=label)
            ax.text(xs[-1], values[-1] + 0.015, fmt.format(values[-1]), ha="center", va="bottom", fontsize=5.6,
                    color=INK, rotation=90)
        ax.set_xticks(range(len(groups)), [f"Q{g}" if g != "all" else "All" for g in groups])
        ax.tick_params(axis="x", length=0, labelcolor=INK)
        ax.tick_params(axis="y", labelcolor=INK2)
        ax.set_ylim(0, 1.18 if metric == "P_10" else 0.55)
        ax.set_title(title, loc="left")
        clean(ax, "y")
        ax.axvline(len(groups) - 1.5, color=AXIS, linewidth=0.6)
    axes[0].legend(loc="upper center", ncol=4, bbox_to_anchor=(1.07, 1.28), handlelength=1, handleheight=0.9,
                   columnspacing=1.4)
    save(fig, out, "m3_ablation", png)


def rn(runs, relevant, out, png):
    fig, axes = plt.subplots(1, len(QUERIES), figsize=(TEXT_WIDTH, 1.55), gridspec_kw={"wspace": 0.08})
    for ax, q in zip(axes, QUERIES):
        for r, (label, run) in enumerate(RN):
            films = runs[run][q][:10]
            for c, film in enumerate(films):
                hit = film in relevant[q]
                ax.add_patch(Rectangle((c + 0.06, r + 0.06), 0.88, 0.88, color=BLUE if hit else EMPTY, linewidth=0))
                ax.text(c + 0.5, r + 0.53, "R" if hit else "N", ha="center", va="center", fontsize=5.2,
                        color="white" if hit else INK2, fontweight="bold" if hit else "normal")
            p10 = sum(f in relevant[q] for f in films) / 10
            ax.text(10.25, r + 0.53, f"{p10:.1f}", ha="left", va="center", fontsize=5.8, color=INK)
        ax.set_xlim(0, 11.3)
        ax.set_ylim(len(RN), 0)
        ax.set_aspect("equal")
        ax.set_xticks([0.5, 4.5, 9.5], ["1", "5", "10"])
        ax.tick_params(axis="x", length=0, labelsize=5.8, pad=1.5)
        ax.set_yticks([r + 0.5 for r in range(len(RN))], [l for l, _ in RN] if q == 1 else [])
        ax.tick_params(axis="y", labelsize=6.3)
        for spine in ax.spines.values():
            spine.set_visible(False)
        ax.set_title(NEEDS[q], loc="left", fontsize=6.3)
    axes[-1].text(10.25, -0.15, "P@10", ha="left", va="bottom", fontsize=5.8, color=INK2)
    save(fig, out, "m3_rn", png)


def sweep(score, out, png):
    fig, axes = plt.subplots(1, 2, figsize=(COLUMN_WIDTH, 1.55), gridspec_kw={"wspace": 0.42})
    weights = [w for w, _ in SWEEP]
    for ax, (metric, title, fmt) in zip(axes, [("map", "MAP", "{:.3f}"), ("P_10", "P@10", "{:.2f}")]):
        values = [score(f"final/sweep/{name}", metric) for _, name in SWEEP]
        ax.plot(weights, values, color=BLUE, linewidth=1.4, marker="o", markersize=3.2, zorder=3)
        best = weights.index(2)
        ax.plot([2], [values[best]], marker="o", markersize=5.5, color=BLUE, markeredgecolor="white",
                markeredgewidth=1, zorder=4)
        ax.annotate(f"final {fmt.format(values[best])}", (2, values[best]), xytext=(3, 4), textcoords="offset points",
                    fontsize=6, color=INK)
        ax.set_xscale("log")
        ax.set_xticks(weights, ["1", "1.5", "2", "3", "4", "6", "10"])
        ax.minorticks_off()
        ax.tick_params(axis="x", labelsize=5.8)
        low, high = min(values), max(values)
        ax.set_ylim(low - (high - low) * 0.5, high + (high - low) * 0.7)
        ax.tick_params(axis="y", labelcolor=INK2, length=0, labelsize=6)
        ax.set_title(title, loc="left")
        ax.set_xlabel("lexical weight (semantic 1)", fontsize=6)
        clean(ax, "y")
    save(fig, out, "m3_sweep", png)


def variants(score, out, png):
    fig, axes = plt.subplots(1, 2, figsize=(COLUMN_WIDTH, 1.45), sharey=True, gridspec_kw={"wspace": 0.1})
    labels = [v[0] for v in VARIANTS]
    colours = [v[2] for v in VARIANTS]
    for ax, (metric, title, xmax, fmt) in zip(axes, [("map", "MAP", 0.37, "{:.3f}"), ("P_10", "P@10", 0.92, "{:.2f}")]):
        hbars(ax, labels, [score(v[1], metric) for v in VARIANTS], colours, xmax, fmt)
        ax.set_title(title, loc="left")
        ax.tick_params(axis="x", labelsize=6)
    save(fig, out, "m3_variants", png)


def feedback(folder, out, png):
    results = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(folder.glob("*.json"))]
    mean = {s: {m: sum(r["macro_average"][s][m] for r in results) / len(results) for m in ("AP", "P@10")}
            for _, s, _ in FEEDBACK}
    fig, axes = plt.subplots(1, 2, figsize=(COLUMN_WIDTH, 1.45), sharey=True, gridspec_kw={"wspace": 0.1})
    for ax, (metric, title, xmax, fmt) in zip(axes, [("AP", "MAP", 0.27, "{:.3f}"), ("P@10", "P@10", 0.8, "{:.3f}")]):
        hbars(ax, [f[0] for f in FEEDBACK], [mean[f[1]][metric] for f in FEEDBACK], [f[2] for f in FEEDBACK], xmax,
              fmt, reference=mean["m2"][metric])
        ax.set_title(title, loc="left")
        ax.tick_params(axis="x", labelsize=6)
    save(fig, out, "m3_feedback", png)


def signals(score, out, png):
    labels = ["No signal (collapse)"] + [s[0] for s in SIGNALS]
    runs = ["collapse"] + [s[1] for s in SIGNALS]
    colours = [OLD] + [YELLOW] * len(SIGNALS)
    fig, axes = plt.subplots(1, 2, figsize=(COLUMN_WIDTH, 3.3), sharey=True,
                             gridspec_kw={"width_ratios": [1.1, 1], "wspace": 0.1})
    for ax, (metric, title, xmax, fmt) in zip(axes, [("map", "MAP", 0.34, "{:.3f}"), ("P_10", "P@10", 0.8, "{:.2f}")]):
        hbars(ax, labels, [score(r, metric) for r in runs], colours, xmax, fmt, reference=score("collapse", metric))
        ax.set_title(title, loc="left")
        ax.tick_params(axis="x", labelsize=6)
        for edge in (0.5, 10.5, 16.5):
            ax.axhline(edge, color=AXIS, linewidth=0.5)
    save(fig, out, "m3_signals", png)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--results", type=Path, default=Path("results"))
    parser.add_argument("--qrels", type=Path, default=Path("qrels"))
    parser.add_argument("--trec-eval", default="trec_eval/trec_eval")
    parser.add_argument("--out", type=Path, default=Path("../documents/m3/latex/figs"))
    parser.add_argument("--png", type=Path, help="folder for PNG previews")
    args = parser.parse_args()
    style()
    relevant = qrels_films(args.qrels)
    names = ({c[1] for c in COMPARISON} | {a[1] for a in ABLATION} | {r[1] for r in RN} | {v[1] for v in VARIANTS}
             | {f"final/sweep/{n}" for _, n in SWEEP} | {"collapse"} | {s[1] for s in SIGNALS})
    metrics, runs = {}, {}
    with tempfile.TemporaryDirectory() as tmp:
        qrels_trec = Path(tmp) / "qrels.trec"
        qrels_trec.write_text("".join(f"{q} 0 {film} 1\n" for q in QUERIES for film in sorted(relevant[q])))
        for name in sorted(names):
            run = args.results / name / "run.trec"
            metrics[name] = trec_eval(args.trec_eval, qrels_trec, run, Path(tmp) / "out.txt")
            runs[name] = read_run(run)

    def score(name, metric, query="all"):
        return float(metrics[name][str(query)][metric])

    args.out.mkdir(parents=True, exist_ok=True)
    if args.png:
        args.png.mkdir(parents=True, exist_ok=True)
    comparison(score, args.out, args.png)
    ablation(score, args.out, args.png)
    rn(runs, relevant, args.out, args.png)
    sweep(score, args.out, args.png)
    variants(score, args.out, args.png)
    feedback(args.results / "feedback", args.out, args.png)
    signals(score, args.out, args.png)
    for name in ("final/final", "improved"):
        print(name, {m: round(score(name, m), 3) for m in ("map", "P_10", "recall_30", "ndcg_cut_10")})


if __name__ == "__main__":
    main()
