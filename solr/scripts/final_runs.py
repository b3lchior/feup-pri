#!/usr/bin/env python3
"""Save the ranked films of every M3 setup as TREC runs, so that they can be scored again offline.

Needs Solr with the cores reviews and reviews_improved, the embeddings written by embed_docs.py
(../data/semantic) and the re-ranking packages of requirements.txt.

  results/<setup>/run.trec            the top 30 films of the M2 and re-ranking setups, as evaluate.sh ranks them
  results/semantic_<kind>/run.trec    the top 30 films of the semantic runs that were judged (from evidence_<kind>.txt)
  results/final/components/*.trec     the top 200 films of the lists that final_eval.py fuses

The semantic lists of the components come from an exact nearest-neighbour search over the stored embeddings,
with the filters of the improved requests (English only; audience reviews only for Q4). Solr's kNN query searches
the same vectors with an approximate (HNSW) index; its top 30 agrees with the exact one on 149 of the 150 films.

The audience-critic gap filter keeps the films whose audience score is at least 25 points above the Tomatometer.
"""

import argparse
import copy
import glob
import json
import re
import sys
from pathlib import Path

import numpy as np
import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
from rerank import rerank  # noqa: E402

QUERIES = range(1, 6)
DEPTH = 200
GAP = 25
GAP_FILTER = f"{{!frange l={GAP}}}sub(film_audience_score,film_tomatometer)"
MODEL = "sentence-transformers/all-MiniLM-L6-v2"
CANDIDATES = 1500  # nearest vectors kept per shard and query, before the best one per film is taken


def write_run(path, ranking, name, depth):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="\n") as out:
        for query_id in sorted(ranking):
            films = ranking[query_id][:depth]
            for rank, film in enumerate(films, start=1):
                out.write(f"{query_id} Q0 {film} {rank} {len(films) + 1 - rank} {name}\n")


def solr_films(uri, core, request):
    if "rerank" in request:
        reply = rerank(request, uri, core)
    else:
        reply = requests.post(f"{uri}/{core}/select", json=request)
        reply.raise_for_status()
        reply = reply.json()
    return [doc["film_imdb_id"] for doc in reply["response"]["docs"]]


def lexical(folder, uri, core, rows=None, gap=False):
    ranking = {}
    for query_id in QUERIES:
        request = json.load(open(folder / f"{query_id:04d}.json"))
        if rows:
            request["params"]["rows"] = str(rows)
        if gap:
            request["filter"] = request.get("filter", []) + [GAP_FILTER]
        ranking[query_id] = solr_films(uri, core, request)
    return ranking


def film_gaps(films_path):
    gaps = {}
    for line in open(films_path, encoding="utf-8"):
        film = json.loads(line)
        if film.get("audience_score") is not None and film.get("tomatometer") is not None:
            gaps[film["imdb_id"]] = film["audience_score"] - film["tomatometer"]
    return gaps


def semantic(kind, emb, requests_by_query, model_name, passages):
    """Rank the films of every query by their nearest vector (a review, a chunk of one, or a plot).

    passages[query][film] keeps the text of that nearest vector, shown on the judging sheet."""
    from sentence_transformers import SentenceTransformer
    model = SentenceTransformer(model_name)
    vectors = model.encode([requests_by_query[q]["query"] for q in QUERIES], normalize_embeddings=True)
    best = {q: {} for q in QUERIES}
    for shard in sorted(glob.glob(str(emb / kind / "shard_*.npy"))):
        scores = np.load(shard) @ vectors.T
        meta = [json.loads(line) for line in open(shard[:-4] + ".jsonl", encoding="utf-8")]
        english = np.array([m.get("language") == "en" for m in meta])
        audience = np.array([m.get("perspective") == "audience" for m in meta])
        for column, query_id in enumerate(QUERIES):
            filters = requests_by_query[query_id].get("filter", [])
            keep = english & audience if "perspective:audience" in filters else english
            column_scores = np.where(keep, scores[:, column], -np.inf)
            top = np.argpartition(-column_scores, min(CANDIDATES, len(meta) - 1))[:CANDIDATES]
            for i in top:
                if np.isfinite(column_scores[i]):
                    film = meta[i]["film_imdb_id"]
                    if column_scores[i] > best[query_id].get(film, -np.inf):
                        best[query_id][film] = float(column_scores[i])
                        passages[query_id][film] = {"source": meta[i].get("source"), "perspective": meta[i].get("perspective"),
                                                    "text": meta[i]["chunk_text"]}
    return {q: sorted(best[q], key=lambda film: (-best[q][film], film)) for q in QUERIES}


def evidence_ranking(path):
    ranking, query_id = {}, None
    for line in open(path, encoding="utf-8"):
        header = re.match(r"=== (\d+):", line)
        if header:
            query_id = int(header[1])
            ranking[query_id] = []
            continue
        row = re.match(r"\s*\d+\. .* (tt\d+) \[", line)
        if row:
            ranking[query_id].append(row[1])
    return ranking


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--uri", default="http://localhost:8983/solr")
    parser.add_argument("--core", default="reviews")
    parser.add_argument("--improved-core", default="reviews_improved")
    parser.add_argument("--emb", type=Path, default=Path("../data/semantic"))
    parser.add_argument("--films", type=Path, default=Path("../data/documents/films.jsonl"))
    parser.add_argument("--results", type=Path, default=Path("results"))
    parser.add_argument("--passages", type=Path, default=Path("../data/judging/semantic_passages.jsonl"))
    args = parser.parse_args()

    q = Path("queries")
    top30 = {
        "baseline": lexical(q / "baseline", args.uri, args.core),
        "analysis_only": lexical(q / "baseline", args.uri, args.improved_core),
        "improved": lexical(q / "improved", args.uri, args.improved_core),
    }
    for setup in ("bi_encoder", "cross_encoder", "cross_encoder_100"):
        top30[setup] = lexical(q / setup, args.uri, args.improved_core)
        print(f"{setup}: re-ranked", flush=True)
    for setup, ranking in top30.items():
        write_run(args.results / setup / "run.trec", ranking, setup, 30)
    for kind in ("whole", "chunks"):
        write_run(args.results / f"semantic_{kind}" / "run.trec",
                  evidence_ranking(args.results / "semantic" / f"evidence_{kind}.txt"), f"semantic_{kind}", 30)

    improved = {query_id: json.load(open(q / "improved" / f"{query_id:04d}.json")) for query_id in QUERIES}
    gaps = film_gaps(args.films)
    components = {
        "improved": lexical(q / "improved", args.uri, args.improved_core, rows=DEPTH),
        "improved_gap": lexical(q / "improved", args.uri, args.improved_core, rows=DEPTH, gap=True),
        "cross_encoder": top30["cross_encoder"],
        "cross_encoder_gap": lexical(q / "cross_encoder", args.uri, args.improved_core, gap=True),
    }
    passages = {kind: {query_id: {} for query_id in QUERIES} for kind in ("chunks", "whole")}
    for kind in ("chunks", "whole"):
        ranking = semantic(kind, args.emb, improved, MODEL, passages[kind])
        components[f"semantic_{kind}"] = ranking
        components[f"semantic_{kind}_gap"] = {query_id: [f for f in films if gaps.get(f, -999) >= GAP]
                                              for query_id, films in ranking.items()}
        print(f"semantic {kind}: searched", flush=True)
    for name, ranking in components.items():
        write_run(args.results / "final" / "components" / f"{name}.trec", ranking, name, DEPTH)
    # review text stays in ../data, which git ignores, like the judging sheets
    args.passages.parent.mkdir(parents=True, exist_ok=True)
    with open(args.passages, "w", encoding="utf-8", newline="\n") as out:
        for kind, by_query in passages.items():
            for query_id, films in by_query.items():
                for film, passage in films.items():
                    out.write(json.dumps({"kind": kind, "query": query_id, "film": film} | passage, ensure_ascii=False) + "\n")
    print(f"runs written under {args.results}")
