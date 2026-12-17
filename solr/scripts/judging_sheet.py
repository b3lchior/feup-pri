#!/usr/bin/env python3
"""Write one judging sheet with every film that a compared setup puts in its top 30 and that nobody has judged yet,
plus the labels the group still has to confirm. Mark each film, then run apply_judgments.py.

Needs Solr (reviews_improved) for the matching reviews and the passages saved by final_runs.py.
"""

import argparse
import json
import re
from pathlib import Path

import requests

QUERIES = range(1, 6)
# Setups whose films are judged. The gap filter on every need is evaluated but, as for gap_frange_all, its
# films are not judged: the filter makes no sense for needs that do not ask for it.
SKIP = {"gap_every_query"}
LEGACY = ["baseline", "analysis_only", "improved", "bi_encoder", "cross_encoder", "cross_encoder_100",
          "semantic_whole", "semantic_chunks"]
CONFIRM = [  # (query, film, current label, question)
    (1, "tt0974015", "relevant", "It matches the need only partially. Does a partial match count as relevant?"),
    (1, "tt0382625", "relevant", "It matches the need only partially. Does a partial match count as relevant?"),
    (3, "tt0079944", "relevant", "It matches the need only partially. Does a partial match count as relevant?"),
    (1, "tt0449059", "relevant", "Critics liked it as much as audiences did (91 and 91). Is it relevant?"),
]


def read_run(path):
    ranking = {q: [] for q in QUERIES}
    rows = [line.split() for line in open(path) if line.strip()]
    for query, _, film, _, score, _ in sorted(rows, key=lambda r: (int(r[0]), -float(r[4]))):
        ranking[int(query)].append(film)
    return ranking


def runs(results):
    found = {name: results / name / "run.trec" for name in LEGACY}
    for path in sorted((results / "final").glob("**/run.trec")):
        found[path.parent.relative_to(results / "final").as_posix()] = path
    return {name: read_run(path) for name, path in found.items() if path.exists() and name not in SKIP}


def evidence(uri, core, query_file, film):
    request = json.load(open(query_file))
    words = [w for w in re.findall(r"\w+", request["query"].lower()) if len(w) > 2]
    request["fields"] = "id, perspective, summary, quote, text"
    request["filter"] = request.get("filter", []) + [f"film_imdb_id:{film}"]
    request["params"].update({"group": "false", "rows": "2", "hl": "true", "hl.fl": "text", "hl.snippets": "1",
                              "hl.fragsize": "300", "hl.method": "unified", "hl.q": " ".join(words)})
    for key in ("group.field", "group.main"):
        request["params"].pop(key, None)
    reply = requests.post(f"{uri}/{core}/select", json=request).json()
    lines = []
    for doc in reply.get("response", {}).get("docs", []):
        snippet = reply.get("highlighting", {}).get(doc["id"], {}).get("text", [""])[0] or doc.get("text", "")[:300]
        heading = doc.get("summary") or doc.get("quote") or ""
        heading = f' "{heading}"' if heading else ""
        lines.append(f"- {doc['perspective']} review{heading}: " + re.sub(r"</?em>", "**", snippet).replace("\n", " "))
    return lines


def block(query_id, film_id, film, lines, passage, note, question=None):
    gap = ""
    if film.get("audience_score") is not None and film.get("tomatometer") is not None:
        gap = f"Tomatometer {film['tomatometer']}, audience {film['audience_score']}"
    plot = (film.get("plot_summary") or "").replace("\n", " ")
    out = [f"### Q{query_id} · {film_id} · {film.get('title')} ({film.get('year')})", "",
           " · ".join(x for x in (gap, note) if x), ""]
    if question:
        out += [f"**{question}**", ""]
    out += [f"Plot: {plot[:700]}{'…' if len(plot) > 700 else ''}", ""]
    out += lines or ["- no review matches the keyword query"]
    if passage:
        out.append(f"- passage found by the semantic search ({passage['perspective']}): "
                   + passage["text"][:400].replace("\n", " ") + ("…" if len(passage["text"]) > 400 else ""))
    out += ["", "Relevant: [ ] yes  [ ] no", ""]
    return out


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--results", type=Path, default=Path("results"))
    parser.add_argument("--judged", type=Path, default=Path("judged"))
    parser.add_argument("--films", type=Path, default=Path("../data/documents/films.jsonl"))
    parser.add_argument("--passages", type=Path, default=Path("../data/judging/semantic_passages.jsonl"))
    parser.add_argument("--uri", default="http://localhost:8983/solr")
    parser.add_argument("--core", default="reviews_improved")
    parser.add_argument("--out", type=Path, default=Path("../data/judging/m3_final.md"))
    args = parser.parse_args()

    films = {}
    for line in open(args.films, encoding="utf-8"):
        film = json.loads(line)
        films[film["imdb_id"]] = film
    passages = {}
    for line in open(args.passages, encoding="utf-8"):
        p = json.loads(line)
        if p["kind"] == "chunks" or (p["query"], p["film"]) not in passages:
            passages[(p["query"], p["film"])] = p
    judged = {int(p.stem): set(p.read_text().split()) for p in args.judged.glob("*.txt")}
    rankings = runs(args.results)
    queries = {q: json.load(open(f"queries/improved/{q:04d}.json")) for q in QUERIES}

    lines = ["# M3 judging sheet", "",
             "For each film, tick one box: `[x] yes` if the film is relevant to the need, `[x] no` if it is not.",
             "Judge the film against the whole need, as for the earlier qrels. Leave both boxes empty to skip a film.",
             "Then run `make final-apply` in solr/ (it reads this file), and `make final-evaluate`.", ""]
    total = 0
    lines += ["## Labels to confirm", "", "These films are already in the qrels; the sheet asks whether they stay there.", ""]
    for query_id, film_id, current, question in CONFIRM:
        lines += block(query_id, film_id, films[film_id], evidence(args.uri, args.core, f"queries/improved/{query_id:04d}.json", film_id),
                       passages.get((query_id, film_id)), f"now {current}", question)
    for query_id in QUERIES:
        best = {}
        for name, ranking in rankings.items():
            for rank, film_id in enumerate(ranking[query_id][:30], start=1):
                if film_id not in judged.get(query_id, set()):
                    best.setdefault(film_id, []).append((rank, name))
        order = sorted(best, key=lambda f: (min(r for r, _ in best[f]), f))
        lines += [f"## Q{query_id}: {queries[query_id]['query']}", "", f"{len(order)} films not judged yet.", ""]
        for film_id in order:
            where = sorted(best[film_id])
            note = "in the top 30 of " + ", ".join(f"{name} (rank {rank})" for rank, name in where[:4])
            if len(where) > 4:
                note += f" and {len(where) - 4} more"
            lines += block(query_id, film_id, films[film_id],
                           evidence(args.uri, args.core, f"queries/improved/{query_id:04d}.json", film_id),
                           passages.get((query_id, film_id)), note)
        total += len(order)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text("\n".join(lines), encoding="utf-8")
    print(f"{args.out}: {len(CONFIRM)} labels to confirm and {total} films to judge")
