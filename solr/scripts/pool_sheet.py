#!/usr/bin/env python3

import argparse
import glob
import json
import re
from pathlib import Path

import requests

STOP = {"a", "an", "and", "about", "but", "by", "film", "films", "for", "in", "is", "it",
        "of", "on", "or", "that", "the", "this", "to", "was", "were", "where", "with"}


def load_films(films_path):
    films = {}
    for line in open(films_path):
        film = json.loads(line)
        films[film["imdb_id"]] = film
    return films


def parse_run(text):
    queries, core = text.split(":")
    return Path(queries), core


def top_films(query_file, uri, core, depth):
    query = json.load(open(query_file))
    query["params"]["rows"] = str(depth)
    if "rerank" in query:
        from rerank import rerank
        reply = rerank(query, uri, core)
    else:
        reply = requests.post(f"{uri}/{core}/select", json=query).json()
    return [doc["film_imdb_id"] for doc in reply["response"]["docs"]]


def fetch_evidence(query_file, filter_file, ids, uri, core):
    query = json.load(open(query_file))
    words = [w for w in re.findall(r"\w+", query["query"].lower()) if w not in STOP]
    query["fields"] = "id, film_imdb_id, perspective, summary"
    query["filter"] = json.load(open(filter_file)).get("filter", []) + [f"film_imdb_id:({' OR '.join(ids)})"]
    query["params"].update({
        "group.main": "false", "group.limit": "2", "rows": str(len(ids)), "hl": "true",
        "hl.fl": "text", "hl.snippets": "1", "hl.fragsize": "250", "hl.method": "unified",
        "hl.q": " ".join(words),
    })
    reply = requests.post(f"{uri}/{core}/select", json=query).json()
    found = {g["groupValue"]: g["doclist"]["docs"] for g in reply["grouped"]["film_imdb_id"]["groups"]}
    return query["query"], found, reply["highlighting"]


def build_sheet(stem, query_text, new_ids, films, found, highlights):
    lines = [f"# Pool of query {stem}: {query_text}", "",
             f"{len(new_ids)} films not judged yet. Tick the relevant ones, then add their ids to qrels/{stem}.txt.", ""]
    for number, film_id in enumerate(new_ids, start=1):
        film = films[film_id]
        lines += [f"## {number}. {film['title']} ({film.get('year')}) - {film_id}",
                  f"Plot: {film.get('plot_summary') or ''}"]
        for doc in found.get(film_id, []):
            snippet = highlights.get(doc["id"], {}).get("text", [""])[0]
            headline = f' "{doc["summary"]}"' if doc.get("summary") else ""
            lines.append(f"- {doc['perspective']}{headline}: " + re.sub(r"</?em>", "**", snippet).replace("\n", " "))
        lines += ["- [ ] relevant", ""]
    return "\n".join(lines)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Write sheets for the films of the pool that are not judged yet.")
    parser.add_argument("--run", action="append", required=True, type=parse_run)
    parser.add_argument("--judged", action="append", required=True, type=parse_run)
    parser.add_argument("--qrels", type=Path, default=Path("qrels"))
    parser.add_argument("--depth", type=int, default=30)
    parser.add_argument("--uri", default="http://localhost:8983/solr")
    parser.add_argument("--films", type=Path, default=Path("../data/documents/films.jsonl"))
    parser.add_argument("--out", type=Path, default=Path("../data/judging/pool"))
    args = parser.parse_args()

    films = load_films(args.films)
    args.out.mkdir(parents=True, exist_ok=True)
    evidence_dir, filter_dir, evidence_core = args.judged[0][0], args.run[0][0], args.run[0][1]

    for query_file in sorted(glob.glob(evidence_dir.joinpath("*.json").as_posix())):
        stem = Path(query_file).stem
        qrels_file = args.qrels / f"{stem}.txt"
        judged = {line.strip() for line in open(qrels_file) if line.strip()} if qrels_file.exists() else set()
        for queries, core in args.judged:
            judged |= set(top_films(queries / f"{stem}.json", args.uri, core, 30))

        ranks = {}
        for queries, core in args.run:
            for rank, film_id in enumerate(top_films(queries / f"{stem}.json", args.uri, core, args.depth), start=1):
                ranks[film_id] = min(rank, ranks.get(film_id, rank))

        new_ids = sorted((i for i in ranks if i not in judged), key=lambda i: (ranks[i], i))
        query_text, found, highlights = ("", {}, {})
        if new_ids:
            query_text, found, highlights = fetch_evidence(
                query_file, filter_dir / f"{stem}.json", new_ids, args.uri, evidence_core)
        args.out.joinpath(f"{stem}.md").write_text(build_sheet(stem, query_text, new_ids, films, found, highlights))
        print(f"{stem}: pool {len(ranks)} films, {len(new_ids)} not judged yet")
