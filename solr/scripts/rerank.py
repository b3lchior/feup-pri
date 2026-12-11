#!/usr/bin/env python3

import argparse
import copy
import csv
import json
import statistics
import time
from pathlib import Path

import requests
from sentence_transformers import CrossEncoder, SentenceTransformer

MODELS = {}
BATCH = 8


def select(uri, core, request):
    reply = requests.post(f"{uri}/{core}/select", json=request)
    reply.raise_for_status()
    return reply.json()


def candidates(request, uri, core, settings):
    request = copy.deepcopy(request)
    request["fields"] += ", id, summary, quote, text"
    request["params"].update({"group.main": "false", "group.limit": str(settings["reviews"]),
                              "rows": str(settings["candidates"])})
    groups = select(uri, core, request)["grouped"]["film_imdb_id"]["groups"]
    return [group["doclist"]["docs"] for group in groups]


def review_text(doc):
    text = doc.get("text", "")
    heading = doc.get("summary") or doc.get("quote") or ""
    return f"{heading}\n{text}" if heading and heading not in text else text


def load(settings):
    if settings["model"] not in MODELS:
        kind = CrossEncoder if settings["encoder"] == "cross" else SentenceTransformer
        MODELS[settings["model"]] = kind(settings["model"])
    return MODELS[settings["model"]]


def score(query, texts, settings):
    model = load(settings)
    if settings["encoder"] == "cross":
        return model.predict([(query, text) for text in texts], batch_size=BATCH).tolist()
    vectors = model.encode([query] + texts, batch_size=BATCH, normalize_embeddings=True)
    return (vectors[1:] @ vectors[0]).tolist()


def order(films, scores):
    ranked, position = [], 0
    for docs in films:
        film_scores = scores[position:position + len(docs)]
        best = film_scores.index(max(film_scores))
        ranked.append(docs[best] | {"score": film_scores[best]})
        position += len(docs)
    return sorted(ranked, key=lambda doc: doc["score"], reverse=True)


def rerank(request, uri, core):
    request = copy.deepcopy(request)
    settings = request.pop("rerank")
    films = candidates(request, uri, core, settings)
    scores = score(request["query"], [review_text(doc) for docs in films for doc in docs], settings)
    ranked = order(films, scores)
    return {"response": {"numFound": len(ranked), "docs": ranked[:int(request["params"]["rows"])]}}


def timed(function, *args):
    start = time.perf_counter()
    result = function(*args)
    return result, (time.perf_counter() - start) * 1000


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Time every re-ranking setup against the improved request it starts from.")
    parser.add_argument("setups", nargs="*", type=Path,
                        default=[Path("queries/bi_encoder"), Path("queries/cross_encoder"), Path("queries/cross_encoder_100")])
    parser.add_argument("--core", default="reviews_improved")
    parser.add_argument("--repeats", type=int, default=5)
    parser.add_argument("--out", type=Path, default=Path("results/rerank_timing.tsv"))
    parser.add_argument("--uri", default="http://localhost:8983/solr")
    args = parser.parse_args()

    table = [["setup", "query", "films", "reviews", "improved ms", "first stage ms", "model ms", "added ms"]]
    for folder in args.setups:
        rows = []
        for query_file in sorted(folder.glob("*.json")):
            request = json.load(open(query_file))
            settings = request.pop("rerank")
            rerank(request | {"rerank": settings}, args.uri, args.core)
            runs = []
            for _ in range(args.repeats):
                _, improved_ms = timed(select, args.uri, args.core, request)
                films, first_ms = timed(candidates, request, args.uri, args.core, settings)
                texts = [review_text(doc) for docs in films for doc in docs]
                _, model_ms = timed(score, request["query"], texts, settings)
                runs.append((improved_ms, first_ms, model_ms, first_ms + model_ms - improved_ms))
            rows.append([len(films), len(texts)] + [statistics.median(column) for column in zip(*runs)])
        for query_file, row in zip(sorted(folder.glob("*.json")), rows):
            table.append([folder.name, str(int(query_file.stem))] + [str(v) for v in row[:2]] + [f"{v:.0f}" for v in row[2:]])
        table.append([folder.name, "mean"] + [f"{statistics.mean(column):.0f}" for column in zip(*rows)])

    args.out.parent.mkdir(parents=True, exist_ok=True)
    with open(args.out, "w") as out:
        csv.writer(out, delimiter="\t", lineterminator="\n").writerows(table)
    for row in table:
        print("".join(cell.ljust(18) for cell in row))
