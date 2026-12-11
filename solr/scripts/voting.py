#!/usr/bin/env python3

import argparse
import copy
import csv
import json
import subprocess
import tempfile
from pathlib import Path

import requests

SIZES = [500, 1000, 2000, 5000]
PLOT = "film_plot_summary"


def select(uri, core, request):
    reply = requests.post(f"{uri}/{core}/select", json=request)
    reply.raise_for_status()
    return reply.json()


def ungrouped(request, params, drop=()):
    request = copy.deepcopy(request)
    for key in ("group", "group.field", "group.main") + drop:
        request["params"].pop(key, None)
    request["params"].update(params)
    return request


def ballots(request, uri, core, size):
    fields = request["params"]["qf"].split()
    review_qf = " ".join(field for field in fields if not field.startswith(PLOT))
    plot_qf = " ".join(field for field in fields if field.startswith(PLOT))
    found = select(uri, core, ungrouped(request, {"qf": review_qf, "rows": str(size)}))["response"]["docs"]
    plots = []
    if plot_qf:
        grouped = {"qf": plot_qf, "rows": "5000", "group": "true", "group.field": "film_imdb_id", "group.main": "true"}
        plots = select(uri, core, ungrouped(request, grouped, ("pf2", "pf3", "ps2", "ps3")))["response"]["docs"]
    return found, {doc["film_imdb_id"]: doc for doc in plots}


def collect(found, plots):
    best, reviews = {}, {}
    for doc in found:
        best.setdefault(doc["film_imdb_id"], doc)
        reviews.setdefault(doc["film_imdb_id"], []).append(doc["score"])
    for film, doc in plots.items():
        best.setdefault(film, doc)
    votes = {film: sorted(reviews.get(film, []) + ([plots[film]["score"]] if film in plots else []), reverse=True)
             for film in best}
    return best, reviews, votes


def top(table, rows):
    return sorted(table, key=lambda film: (table[film], film), reverse=True)[:rows]


def rank(request, uri, core):
    request = copy.deepcopy(request)
    vote = request.pop("vote")
    best, _, votes = collect(*ballots(request, uri, core, vote["reviews"]))
    scores = {film: sum(film_votes[:vote["best"]]) / vote["best"] for film, film_votes in votes.items()}
    films = top(scores, int(request["params"].get("rows", 10)))
    return {"response": {"numFound": len(scores), "docs": [best[film] | {"score": scores[film]} for film in films]}}


def grid(found, plots, totals, rows):
    runs = {}
    for size in SIZES:
        _, reviews, votes = collect(found[:size], plots)
        tables = {"max": {film: v[0] for film, v in votes.items()},
                  "sum": {film: sum(v) for film, v in votes.items()},
                  "mnz": {film: sum(v) * len(v) for film, v in votes.items()}}
        for k in (3, 5, 10):
            tables[f"top{k}"] = {film: sum(v[:k]) / k for film, v in votes.items()}
        tables["share"] = {film: (len(reviews[film]) / totals[film], sum(votes[film])) for film in reviews}
        for rule, table in tables.items():
            runs[f"{rule}_K{size}"] = top(table, rows)
    return runs


def film_counts(request, uri, core):
    counts = {"query": "*:*", "filter": request.get("filter", []), "params": {
        "rows": "0", "facet": "true", "facet.field": "film_imdb_id", "facet.limit": "-1", "facet.mincount": "1"}}
    flat = select(uri, core, counts)["facet_counts"]["facet_fields"]["film_imdb_id"]
    return dict(zip(flat[::2], flat[1::2]))


def evaluate(trec_eval, qrels_path, ranking, folder):
    run_path = folder / "run.txt"
    run_path.write_text("".join(f"{query_id} Q0 {film} {rank} {len(films) + 1 - rank} run\n"
                                for query_id, films in sorted(ranking.items())
                                for rank, film in enumerate(films, start=1)))
    command = [trec_eval, "-q", "-c", "-m", "map", "-m", "P.10", "-m", "recall.30", str(qrels_path), str(run_path)]
    output = subprocess.run(command, capture_output=True, text=True, check=True).stdout
    return {(measure, query): float(value) for measure, query, value in (line.split() for line in output.splitlines())}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Evaluate every voting rule and number of reviews against the improved setup.")
    parser.add_argument("--queries", type=Path, default=Path("queries/voting"))
    parser.add_argument("--core", default="reviews_improved")
    parser.add_argument("--qrels", type=Path, default=Path("qrels"))
    parser.add_argument("--out", type=Path, default=Path("results/voting/grid.tsv"))
    parser.add_argument("--uri", default="http://localhost:8983/solr")
    parser.add_argument("--trec-eval", default="trec_eval/trec_eval")
    args = parser.parse_args()

    runs = {"improved": {}}
    for query_file in sorted(args.queries.glob("*.json")):
        query_id = int(query_file.stem)
        request = json.load(open(query_file))
        request.pop("vote")
        rows = int(request["params"]["rows"])
        runs["improved"][query_id] = [doc["film_imdb_id"] for doc in select(args.uri, args.core, request)["response"]["docs"]]
        found, plots = ballots(request, args.uri, args.core, max(SIZES))
        for name, films in grid(found, plots, film_counts(request, args.uri, args.core), rows).items():
            runs.setdefault(name, {})[query_id] = films

    query_ids = sorted(runs["improved"])
    header = ["run", "MAP", "P@10", "R@30"] + [f"AP Q{query_id}" for query_id in query_ids]
    table = [header]
    with tempfile.TemporaryDirectory() as folder:
        qrels_path = Path(folder) / "qrels.txt"
        qrels_path.write_text("".join(f"{int(path.stem)} 0 {line.strip()} 1\n"
                                      for path in sorted(args.qrels.glob("*.txt")) for line in open(path) if line.strip()))
        for name, ranking in runs.items():
            values = evaluate(args.trec_eval, qrels_path, ranking, Path(folder))
            table.append([name] + [f"{values[(measure, 'all')]:.3f}" for measure in ("map", "P_10", "recall_30")]
                         + [f"{values[('map', str(query_id))]:.3f}" for query_id in query_ids])

    args.out.parent.mkdir(parents=True, exist_ok=True)
    with open(args.out, "w") as out:
        csv.writer(out, delimiter="\t", lineterminator="\n").writerows(table)
    for row in table:
        print("".join(cell.ljust(12) for cell in row))
