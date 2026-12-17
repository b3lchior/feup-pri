#!/usr/bin/env python3
"""Evaluate M2, personal feedback, and three-member shared consensus.

The held-out member's votes drive the personal run; the other members' votes drive the shared
run. Writes the metrics and each run's top 30, with the number of films nobody judged if --judged
names the folder of judged films (unjudged films count as not relevant)."""

import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[2]
STOP = set("a an and are as at be been but by can for from had has have he her hers him his i if in into is it its me my of on or our she that the their them then there they this to too us was we were what when where which who will with you your film movie review reviews about although critics audience audiences liked dislike".split())
TOKEN = re.compile(r"[a-z][a-z']{2,}")


def norm(value):
    value = re.sub(r"[^\w\s']", " ", str(value).lower())
    return " ".join(value.split())


def quote(value):
    return '"' + str(value).replace('\\', '\\\\').replace('"', '\\"') + '"'


def solr(url, core, payload):
    req = Request(f"{url.rstrip('/')}/{core}/select", data=json.dumps(payload).encode(),
                  headers={"Content-Type": "application/json"}, method="POST")
    with urlopen(req, timeout=60) as response:
        return json.loads(response.read())


def terms_for_films(url, core, ids, query):
    counts = Counter()
    for film_id in ids:
        try:
            data = solr(url, core, {"query": query, "filter": [f"film_imdb_id:{quote(film_id)}", "language:en"],
                                   "fields": "text", "params": {"defType": "edismax", "qf": "text summary^2 quote^2 film_plot_summary",
                                                                     "rows": 5, "sort": "score desc"}})
            for doc in data.get("response", {}).get("docs", []):
                counts.update(word for word in TOKEN.findall(doc.get("text", "").lower()) if word not in STOP)
        except Exception as exc:
            print(f"warning: could not read reviews for {film_id}: {exc}", file=sys.stderr)
    return [word for word, _ in counts.most_common(8)]


def query_request(template, boosts):
    request = dict(template)
    # text is needed to down-rank reviews that use the disliked terms
    request["fields"] = "film_imdb_id,score,text"
    params = dict(request.get("params", {}))
    params["rows"] = 1000
    params.pop("fl", None)
    if boosts:
        params["bq"] = boosts
    request["params"] = params
    return request


def ranking(response):
    docs = response.get("grouped", {}).get("film_imdb_id", {}).get("doclist", {}).get("docs")
    if docs is None:
        docs = response.get("response", {}).get("docs", [])
    return docs


def downrank_disliked(docs, terms, film_ids, shared_disliked_ids=()):
    term_set = set(terms)
    disliked_ids = set(film_ids)
    shared_disliked = set(shared_disliked_ids)
    for doc in docs:
        text_terms = set(TOKEN.findall((doc.get("text") or "").lower()))
        matches = len(term_set & text_terms)
        score = float(doc.get("score") or 0)
        factor = max(0.1, 1.0 - 0.25 * matches)
        if doc.get("film_imdb_id") in disliked_ids:
            factor *= 0.1
        elif doc.get("film_imdb_id") in shared_disliked:
            factor *= 0.2
        doc["score"] = score * factor
    return sorted(docs, key=lambda doc: float(doc.get("score") or 0), reverse=True)


def metrics(ranked, relevant):
    rel = set(relevant)
    if not rel:
        return None
    seen = 0
    precision_sum = 0.0
    for rank, film in enumerate(ranked, 1):
        if film in rel:
            seen += 1
            precision_sum += seen / rank
    return {"AP": precision_sum / len(rel), "P@10": sum(f in rel for f in ranked[:10]) / 10,
            "R@30": sum(f in rel for f in ranked[:30]) / len(rel)}


def read_qrels(folder, user, query_id):
    path = folder / f"{query_id}.txt" if user is None else folder / user / f"{query_id}.txt"
    if not path.exists():
        return None
    return [line.strip() for line in path.read_text().splitlines() if line.strip() and not line.startswith("#")]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--queries", type=Path, default=ROOT / "solr/queries/improved")
    parser.add_argument("--qrels", type=Path, default=ROOT / "data/judging/personal_qrels")
    parser.add_argument("--pooled-qrels", action="store_true",
                        help="Use flat shared query qrels rather than per-user qrels (exploratory only)")
    parser.add_argument("--feedback", type=Path, default=ROOT / "feedback/feedback.json")
    parser.add_argument("--held-out", required=True, help="Profile evaluated as the fourth member")
    parser.add_argument("--members", nargs="+", default=["Catarina", "Sara", "João", "Tiago"])
    parser.add_argument("--solr-url", default="http://localhost:8983/solr")
    parser.add_argument("--core", default="reviews_improved")
    parser.add_argument("--judged", type=Path, help="Folder of judged films per query, to count unjudged films")
    parser.add_argument("--output", type=Path, help="Output path (default: feedback_results_<held-out>.json)")
    args = parser.parse_args()
    if args.held_out not in args.members or len(args.members) < 4:
        parser.error("--held-out must be one of at least four --members")
    qrels_user = None if args.pooled_qrels else args.held_out
    qrel_paths = [args.qrels / f"{path.stem}.txt" if qrels_user is None
                  else args.qrels / qrels_user / f"{path.stem}.txt"
                  for path in args.queries.glob("*.json")]
    if not any(path.is_file() for path in qrel_paths):
        parser.error("No qrels found for this evaluation; provide per-user qrels or use --pooled-qrels with flat qrels")
    feedback_rows = json.loads(args.feedback.read_text()) if args.feedback.exists() else []
    unique_feedback = {}
    for row in feedback_rows:
        unique_feedback[(row.get("user", ""), norm(row.get("query", "")), row.get("film_id", ""))] = row
    feedback = list(unique_feedback.values())
    queries = sorted(args.queries.glob("*.json"))
    output = {"held_out": args.held_out, "qrels_mode": f"shared labels ({args.qrels}/)" if args.pooled_qrels else "per-user qrels",
              "training_members": [u for u in args.members if u != args.held_out],
              "systems": {name: [] for name in ("m2", "personal", "personal_likes", "personal_dislikes", "shared")}, "missing_qrels": [],
              "excluded_feedback_films": {}, "training_feedback_films": {}}
    averages = defaultdict(list)
    for query_file in queries:
        query_id = query_file.stem
        template = json.loads(query_file.read_text())
        query = norm(template.get("query", ""))
        template["query"] = query
        rows = [r for r in feedback if norm(r.get("query", "")) == query]
        personal = [r for r in rows if r.get("user") == args.held_out]
        training = [r for r in rows if r.get("user") in output["training_members"]]
        personal_ids = {r["film_id"] for r in personal}
        training_ids = {r["film_id"] for r in training}
        # Exclude only the held-out member's own votes. Training consensus films
        # must remain in the shared run or its direct shared boost cannot be measured.
        excluded = personal_ids
        output["excluded_feedback_films"][query_id] = sorted(excluded)
        output["training_feedback_films"][query_id] = len(training_ids)
        output.setdefault("feedback_used", {})[query_id] = {
            "personal_likes": sum(r.get("vote") == "like" for r in personal),
            "personal_dislikes": sum(r.get("vote") == "dislike" for r in personal)}

        votes = defaultdict(list)
        for row in training:
            votes[row["film_id"]].append(row.get("vote"))
        consensus = [fid for fid, choices in votes.items()
                     if len(choices) >= 3 and choices.count("like") / len(choices) >= 0.70]
        shared_disliked = [fid for fid, choices in votes.items()
                           if len(choices) >= 3 and choices.count("dislike") / len(choices) >= 0.70]
        personal_like = [r["film_id"] for r in personal if r.get("vote") == "like"]
        personal_dislike = [r["film_id"] for r in personal if r.get("vote") == "dislike"]
        query_terms = set(TOKEN.findall(template["query"].lower()))
        liked_terms = [term for term in terms_for_films(args.solr_url, args.core, personal_like, template["query"])
                       if term not in query_terms][:4]
        disliked_terms = terms_for_films(args.solr_url, args.core, personal_dislike, template["query"])
        shared_disliked_terms = terms_for_films(args.solr_url, args.core, shared_disliked, template["query"])
        output["feedback_used"][query_id].update(
            liked_terms=liked_terms, disliked_terms=disliked_terms, consensus_films=len(consensus),
            shared_disliked_films=len(shared_disliked), shared_disliked_terms=shared_disliked_terms)
        systems_boosts = {
            "m2": [],
            "personal": [f"text:{quote(t)}^0.2" for t in liked_terms],
            # ablation of the personal run: the liked-term boosts alone, and the disliked-term penalty alone
            "personal_likes": [f"text:{quote(t)}^0.2" for t in liked_terms],
            "personal_dislikes": [],
            "shared": [f"film_imdb_id:{quote(fid)}^1.0" for fid in consensus],
        }
        qrels = read_qrels(args.qrels, qrels_user, query_id)
        if qrels is None:
            output["missing_qrels"].append(f"{args.held_out}/{query_id}.txt")
            continue
        relevant = [fid for fid in qrels if fid not in excluded]
        judged = read_qrels(args.judged, None, query_id) if args.judged else None
        for system, boosts in systems_boosts.items():
            docs = ranking(solr(args.solr_url, args.core, query_request(template, boosts)))
            if system in ("personal", "personal_dislikes"):
                docs = downrank_disliked(docs, disliked_terms, personal_dislike)
            elif system == "shared":
                docs = downrank_disliked(docs, shared_disliked_terms, (), shared_disliked)
            ranked = [doc["film_imdb_id"] for doc in docs
                      if doc.get("film_imdb_id") and doc["film_imdb_id"] not in excluded][:30]
            result = metrics(ranked, relevant)
            row = {"query": query_id, "metrics": result,
                   "feedback_movies_excluded": len(excluded),
                   "training_feedback_films": len(training_ids),
                   "relevant_after_exclusion": len(set(relevant)),
                   "top30": ranked}
            if judged is not None:
                known = set(judged) | set(qrels)
                row["unjudged_top10"] = sum(f not in known for f in ranked[:10])
                row["unjudged_top30"] = sum(f not in known for f in ranked)
            output["systems"][system].append(row)
            if result:
                averages[system].append(result)
    output["macro_average"] = {
        system: {metric: sum(row[metric] for row in rows) / len(rows) for metric in ("AP", "P@10", "R@30")}
        for system, rows in averages.items() if rows
    }
    if args.output is None:
        args.output = ROOT / "data/judging" / f"feedback_results_{args.held_out}.json"
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(output, indent=2, ensure_ascii=False) + "\n")
    print(json.dumps({"output": str(args.output), "macro_average": output["macro_average"],
                      "missing_qrels": output["missing_qrels"]}, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
