#!/usr/bin/env python3
"""Small local web app for the M3 relevance feedback prototype."""

from __future__ import annotations

import json
import os
import re
from collections import Counter, defaultdict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent
STORE = Path(os.environ.get("FEEDBACK_STORE", ROOT / "feedback.json"))
SOLR_URL = os.environ.get("SOLR_URL", "http://localhost:8983/solr")
SOLR_CORE = os.environ.get("SOLR_CORE", "reviews_improved")
STOP = set("a an and are as at be been but by can for from had has have he her hers him his i if in into is it its me my of on or our she that the their them then there they this to too us was we were what when where which who will with you your film movie review reviews about although critics audience audiences liked dislike".split())
TOKEN = re.compile(r"[a-z][a-z']{2,}")


def load_feedback():
    try:
        value = json.loads(STORE.read_text())
        return value if isinstance(value, list) else []
    except (OSError, json.JSONDecodeError):
        return []


def save_feedback(rows):
    STORE.parent.mkdir(parents=True, exist_ok=True)
    STORE.write_text(json.dumps(rows, indent=2))


def solr(params):
    data = json.dumps(params).encode()
    req = Request(f"{SOLR_URL}/{SOLR_CORE}/select", data=data,
                  headers={"Content-Type": "application/json"}, method="POST")
    with urlopen(req, timeout=20) as response:
        return json.loads(response.read())


def quote_solr(value):
    return '"' + str(value).replace('\\', '\\\\').replace('"', '\\"') + '"'


def feedback_key(row):
    return (row.get("user", ""), row.get("query", "").strip().lower(), row.get("film_id", ""))


def terms_for_films(ids):
    counts = Counter()
    for film_id in ids:
        try:
            data = solr({"query": "*:*", "filter": [f"film_imdb_id:{quote_solr(film_id)}", "language:en"],
                         "fields": "text", "params": {"rows": 5, "sort": "score desc"}})
            docs = data.get("response", {}).get("docs", [])
            for doc in docs:
                for term in TOKEN.findall(doc.get("text", "").lower()):
                    if term not in STOP:
                        counts[term] += 1
        except Exception:
            continue
    return [word for word, _ in counts.most_common(8)]


def search(payload):
    query = str(payload.get("query", "")).strip()
    user = str(payload.get("user", "Guest")).strip() or "Guest"
    if not query:
        raise ValueError("Enter a search description first.")
    feedback = load_feedback()
    normalized = query.lower()
    personal = [r for r in feedback if r.get("user") == user and r.get("query", "").lower() == normalized]
    liked = [r["film_id"] for r in personal if r.get("vote") == "like"]
    disliked = [r["film_id"] for r in personal if r.get("vote") == "dislike"]
    liked_terms = terms_for_films(liked)
    disliked_terms = terms_for_films(disliked)

    votes = defaultdict(list)
    for row in feedback:
        if row.get("query", "").lower() == normalized:
            votes[row.get("film_id")].append(row.get("vote"))
    consensus = []
    for film_id, choices in votes.items():
        likes = choices.count("like")
        if len(choices) >= 3 and likes / len(choices) >= 0.70:
            consensus.append(film_id)

    boosts = [f"text:{quote_solr(term)}^1.5" for term in liked_terms]
    boosts += [f"text:{quote_solr(term)}^-1.0" for term in disliked_terms]
    boosts += [f"film_imdb_id:{quote_solr(fid)}^2.0" for fid in consensus]
    params = {
        "query": query,
        "fields": "film_imdb_id,film_title,film_year,film_tomatometer,film_audience_score,film_imdb_rating,perspective,score,text",
        "filter": ["language:en"],
        "params": {"defType": "edismax", "qf": "text summary^2 quote^2 film_plot_summary",
                   "pf2": "text^2 summary^4 quote^4", "ps2": "2", "pf3": "text^2 summary^4 quote^4",
                   "ps3": "2", "mm": "2<-25% 9<-3", "group": "true", "group.field": "film_imdb_id",
                   "group.main": "true", "rows": 30, "fl": "film_imdb_id,film_title,film_year,film_tomatometer,film_audience_score,film_imdb_rating,perspective,score,text"},
    }
    if boosts:
        params["params"]["bq"] = boosts
    result = solr(params)
    docs = result.get("grouped", {}).get("film_imdb_id", {}).get("doclist", {}).get("docs")
    if docs is None:
        docs = result.get("response", {}).get("docs", [])
    for doc in docs:
        doc["my_vote"] = next((r["vote"] for r in personal if r.get("film_id") == doc.get("film_imdb_id")), None)
        doc["consensus"] = doc.get("film_imdb_id") in consensus
        doc["text"] = (doc.get("text") or "")[:360]
    return {"results": docs, "feedback_count": len(personal), "personal_terms": liked_terms + disliked_terms,
            "consensus_count": len(consensus), "active_users": len({r.get("user") for r in feedback}),
            "message": "Ranking includes your feedback and qualifying shared consensus." if boosts else "Baseline M2 eDisMax ranking. Add feedback to personalize later searches."}


class Handler(BaseHTTPRequestHandler):
    def send_json(self, status, value):
        body = json.dumps(value).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/api/users":
            self.send_json(200, {"users": ["Catarina", "Sara", "João", "Tiago"]})
            return
        if path in ("/", "/index.html"):
            body = (ROOT / "index.html").read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        self.send_error(404)

    def do_POST(self):
        try:
            payload = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
            path = urlparse(self.path).path
            if path == "/api/feedback":
                user, query, film_id, vote = (str(payload.get(k, "")).strip() for k in ("user", "query", "film_id", "vote"))
                if not all((user, query, film_id)) or vote not in ("like", "dislike"):
                    raise ValueError("User, query, film and a like/dislike vote are required.")
                rows = load_feedback()
                key = (user, query.lower(), film_id)
                rows = [r for r in rows if feedback_key(r) != key]
                rows.append({"user": user, "query": query.lower(), "film_id": film_id, "vote": vote})
                save_feedback(rows)
                self.send_json(200, {"ok": True})
            elif path == "/api/search":
                self.send_json(200, search(payload))
            else:
                self.send_error(404)
        except ValueError as exc:
            self.send_json(400, {"error": str(exc)})
        except Exception as exc:
            self.send_json(503, {"error": f"Could not reach Solr at {SOLR_URL}. Start the M2 Solr core first. ({exc})"})

    def log_message(self, *_args):
        pass


if __name__ == "__main__":
    address = os.environ.get("FEEDBACK_HOST", "127.0.0.1")
    port = int(os.environ.get("FEEDBACK_PORT", "8000"))
    print(f"Feedback prototype: http://{address}:{port} (Solr: {SOLR_URL}/{SOLR_CORE})")
    ThreadingHTTPServer((address, port), Handler).serve_forever()
