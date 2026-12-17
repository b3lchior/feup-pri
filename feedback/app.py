#!/usr/bin/env python3
"""Small local web app for the M3 relevance feedback prototype."""

from __future__ import annotations

import json
import os
import re
from collections import Counter, defaultdict
from html.parser import HTMLParser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse
from urllib.error import HTTPError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent
STORE = Path(os.environ.get("FEEDBACK_STORE", ROOT / "feedback.json"))
POSTERS = Path(os.environ.get("POSTER_MAP", ROOT / "posters.json"))
FILMS_FILE = ROOT.parent / "data" / "documents" / "films.jsonl"
SOLR_URL = os.environ.get("SOLR_URL", "http://localhost:8983/solr")
SOLR_CORE = os.environ.get("SOLR_CORE", "reviews_improved")
STOP = set("a an and are as at be been but by can for from had has have he her hers him his i if in into is it its me my of on or our she that the their them then there they this to too us was we were what when where which who will with you your film movie review reviews about although critics audience audiences liked dislike".split())
TOKEN = re.compile(r"[a-z][a-z']{2,}")

# Document signals a search can opt into, with the functions evaluated in
# solr/scripts/make_signal_queries.py. The gap is computed here from the two film
# scores (the same value as film_score_gap), so the M2 core is enough.
# The review rating is stored in a field called "score", hence field(score).
SIGNALS = {
    "audience_gap": {"filter": "{!frange l=25}sub(film_audience_score,film_tomatometer)"},
    "rating_mixed": {"boost": "if(exists(field(score)),sub(1.25,abs(sub(field(score),0.5))),1)"},
    "rating_low": {"boost": "if(exists(field(score)),sub(1.25,mul(0.5,field(score))),1)"},
}


def load_film_catalog():
    catalog = {}
    try:
        with FILMS_FILE.open(encoding="utf-8") as source:
            for line in source:
                film = json.loads(line)
                catalog[film.get("imdb_id")] = film
    except (OSError, json.JSONDecodeError):
        pass
    return catalog


FILM_CATALOG = load_film_catalog()


class HighlightParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.matching = False

    def handle_starttag(self, tag, _attrs):
        if tag == "em":
            self.matching = True

    def handle_endtag(self, tag):
        if tag == "em":
            self.matching = False

    def handle_data(self, data):
        if not data:
            return
        if self.parts and self.parts[-1]["match"] == self.matching:
            self.parts[-1]["text"] += data
        else:
            self.parts.append({"text": data, "match": self.matching})


def highlight_parts(snippet):
    parser = HighlightParser()
    parser.feed(snippet or "")
    return parser.parts


def query_parts(text, query):
    words = sorted({word for word in TOKEN.findall(query.lower()) if word not in STOP}, key=len, reverse=True)
    if not text or not words:
        return [{"text": text or "", "match": False}]
    pattern = re.compile(r"\b(?:" + "|".join(re.escape(word) for word in words) + r")\b", re.IGNORECASE)
    parts = []
    cursor = 0
    for match in pattern.finditer(text):
        if match.start() > cursor:
            parts.append({"text": text[cursor:match.start()], "match": False})
        parts.append({"text": match.group(), "match": True})
        cursor = match.end()
    if cursor < len(text):
        parts.append({"text": text[cursor:], "match": False})
    return parts or [{"text": text, "match": False}]


def load_feedback():
    try:
        value = json.loads(STORE.read_text())
        if not isinstance(value, list):
            return []
        latest = {}
        for row in value:
            latest[feedback_key(row)] = row
        return list(latest.values())
    except (OSError, json.JSONDecodeError):
        return []


def load_posters():
    try:
        value = json.loads(POSTERS.read_text())
        return value if isinstance(value, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def save_feedback(rows):
    STORE.parent.mkdir(parents=True, exist_ok=True)
    STORE.write_text(json.dumps(rows, indent=2))


def solr(params):
    data = json.dumps(params).encode()
    req = Request(f"{SOLR_URL}/{SOLR_CORE}/select", data=data,
                  headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urlopen(req, timeout=20) as response:
            return json.loads(response.read())
    except HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        try:
            error = json.loads(body).get("error", {})
            details = error.get("msg") or error.get("trace") or body[:1200]
        except (json.JSONDecodeError, AttributeError):
            details = body[:1200]
        raise RuntimeError(f"Solr returned HTTP {exc.code}: {details or exc.reason}") from exc


def quote_solr(value):
    return '"' + str(value).replace('\\', '\\\\').replace('"', '\\"') + '"'


def feedback_key(row):
    return (row.get("user", ""), normalize_query(row.get("query", "")), row.get("film_id", ""))


def normalize_query(value):
    value = re.sub(r"[^\w\s']", " ", str(value).lower())
    return " ".join(value.split())


def terms_for_films(ids, query):
    counts = Counter()
    for film_id in ids:
        try:
            data = solr({"query": query, "filter": [f"film_imdb_id:{quote_solr(film_id)}", "language:en"],
                         "fields": "text", "params": {"defType": "edismax", "qf": "text summary^2 quote^2 film_plot_summary",
                                                           "rows": 5, "sort": "score desc"}})
            docs = data.get("response", {}).get("docs", [])
            for doc in docs:
                for term in TOKEN.findall(doc.get("text", "").lower()):
                    if term not in STOP:
                        counts[term] += 1
        except Exception:
            continue
    return [word for word, _ in counts.most_common(8)]


def review_summaries_for_films(ids):
    if not ids:
        return {}
    joined_ids = " OR ".join(ids)
    try:
        result = solr({
            "query": "*:*",
            "fields": "film_imdb_id,summary",
            "filter": ["language:en", "perspective:audience", "summary:[* TO *]", f"film_imdb_id:({joined_ids})"],
            "params": {"group": "true", "group.field": "film_imdb_id", "group.main": "true",
                       "rows": len(ids), "fl": "film_imdb_id,summary"},
        })
        docs = result.get("response", {}).get("docs", [])
        if not docs:
            groups = result.get("grouped", {}).get("film_imdb_id", {}).get("groups", [])
            docs = [group.get("doclist", {}).get("docs", [{}])[0] for group in groups if group.get("doclist", {}).get("docs")]
        return {doc.get("film_imdb_id"): doc.get("summary", "") for doc in docs if doc.get("film_imdb_id") and doc.get("summary")}
    except Exception:
        return {}


def downrank_disliked(docs, terms):
    if not terms:
        return docs
    term_set = set(terms)
    for doc in docs:
        text_terms = set(TOKEN.findall((doc.get("text") or "").lower()))
        matches = len(term_set & text_terms)
        score = float(doc.get("score") or 0)
        doc["score"] = score * max(0.25, 1.0 - 0.15 * matches)
    return sorted(docs, key=lambda doc: float(doc.get("score") or 0), reverse=True)


def search(payload):
    query = str(payload.get("query", "")).strip()
    user = str(payload.get("user", "Guest")).strip() or "Guest"
    if not query:
        raise ValueError("Enter a search description first.")
    signal = str(payload.get("signal") or "").strip()
    if signal and signal not in SIGNALS:
        raise ValueError("Unknown document signal.")
    query = normalize_query(query)
    if not query:
        raise ValueError("Enter some words to search for.")
    feedback = load_feedback()
    normalized = query
    personal = [r for r in feedback if r.get("user") == user and normalize_query(r.get("query", "")) == normalized]
    liked = [r["film_id"] for r in personal if r.get("vote") == "like"]
    disliked = [r["film_id"] for r in personal if r.get("vote") == "dislike"]
    liked_terms = terms_for_films(liked, query)
    disliked_terms = terms_for_films(disliked, query)

    votes = defaultdict(list)
    for row in feedback:
        if normalize_query(row.get("query", "")) == normalized:
            votes[row.get("film_id")].append(row.get("vote"))
    consensus = []
    for film_id, choices in votes.items():
        likes = choices.count("like")
        if len(choices) >= 3 and likes / len(choices) >= 0.70:
            consensus.append(film_id)

    boosts = [f"text:{quote_solr(term)}^1.5" for term in liked_terms]
    boosts += [f"film_imdb_id:{quote_solr(fid)}^2.0" for fid in consensus]
    params = {
        "query": query,
        "fields": "id,film_imdb_id,film_title,film_year,film_genres,film_tomatometer,film_audience_score,film_imdb_rating,perspective,score,text,summary",
        "filter": ["language:en"],
        "params": {"defType": "edismax", "qf": "text summary^2 quote^2 film_plot_summary",
                   "pf2": "text^2 summary^4 quote^4", "ps2": "2", "pf3": "text^2 summary^4 quote^4",
                   "ps3": "2", "mm": "2<-25% 9<-3", "group": "true", "group.field": "film_imdb_id",
                   "group.main": "true", "rows": 100, "fl": "id,film_imdb_id,film_title,film_year,film_genres,film_tomatometer,film_audience_score,film_imdb_rating,perspective,score,text,summary",
                   "hl": "true", "hl.fl": "text,summary,quote", "hl.method": "unified", "hl.snippets": 2,
                   "hl.fragsize": 260, "hl.tag.pre": "<em>", "hl.tag.post": "</em>", "hl.encoder": "html"},
    }
    if boosts:
        params["params"]["bq"] = boosts
    if signal:
        if "filter" in SIGNALS[signal]:
            params["filter"].append(SIGNALS[signal]["filter"])
        if "boost" in SIGNALS[signal]:
            params["params"]["boost"] = SIGNALS[signal]["boost"]
    result = solr(params)
    poster_paths = load_posters()
    highlights = result.get("highlighting", {})
    docs = result.get("grouped", {}).get("film_imdb_id", {}).get("doclist", {}).get("docs")
    if docs is None:
        docs = result.get("response", {}).get("docs", [])
    docs = downrank_disliked(docs, disliked_terms)[:30]
    missing_summary_ids = [doc.get("film_imdb_id") for doc in docs if not doc.get("summary") and doc.get("film_imdb_id")]
    extra_summaries = review_summaries_for_films(missing_summary_ids)
    for doc in docs:
        doc["my_vote"] = next((r["vote"] for r in personal if r.get("film_id") == doc.get("film_imdb_id")), None)
        doc["consensus"] = doc.get("film_imdb_id") in consensus
        path = poster_paths.get(doc.get("film_imdb_id"))
        doc["poster_url"] = f"https://image.tmdb.org/t/p/w342{path}" if path else None
        highlighted = highlights.get(doc.get("id"), {})
        matched_field = next((field for field in ("text", "summary", "quote") if highlighted.get(field)), None)
        text_snippets = highlighted.get("text", [])
        summary_snippets = highlighted.get("summary", [])
        doc["review_parts"] = highlight_parts(text_snippets[0]) if text_snippets else query_parts((doc.get("text") or "")[:500], query)
        doc["review_match_source"] = {"text": "review text", "summary": "review summary", "quote": "critic quote"}.get(matched_field, "review text")
        doc["highlight_terms"] = list(dict.fromkeys(part["text"] for part in doc["review_parts"] if part["match"]))
        film = FILM_CATALOG.get(doc.get("film_imdb_id"), {})
        doc["film_summary"] = film.get("plot_summary", "")
        doc["summary_parts"] = query_parts(doc["film_summary"], query)
        doc["review_summary"] = doc.get("summary") or extra_summaries.get(doc.get("film_imdb_id"), "")
        doc["review_summary_parts"] = highlight_parts(summary_snippets[0]) if summary_snippets else query_parts(doc["review_summary"], query)
        doc["film_directors"] = film.get("directors", [])
        doc["film_content_rating"] = film.get("content_rating", "")
        doc["film_duration"] = film.get("duration_minutes")
        doc["film_genres"] = doc.get("film_genres") or film.get("genres", [])
        doc["review_excerpt"] = "".join(part["text"] for part in doc["review_parts"])
    if boosts:
        message = "Ranking includes your feedback and qualifying shared consensus."
    elif signal:
        message = "M2 eDisMax ranking with a document signal."
    else:
        message = "Baseline M2 eDisMax ranking. Add feedback to personalize later searches."
    return {"results": docs, "signal": signal, "feedback_count": len(personal), "personal_terms": liked_terms + disliked_terms,
            "consensus_count": len(consensus), "active_users": len({r.get("user") for r in feedback}),
            "message": message}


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
                if not all((user, query, film_id)) or vote not in ("like", "dislike", "remove"):
                    raise ValueError("User, query and film are required, with a like, dislike or remove action.")
                rows = load_feedback()
                key = (user, normalize_query(query), film_id)
                rows = [r for r in rows if feedback_key(r) != key]
                if vote != "remove":
                    rows.append({"user": user, "query": normalize_query(query), "film_id": film_id, "vote": vote})
                save_feedback(rows)
                self.send_json(200, {"ok": True, "vote": None if vote == "remove" else vote})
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
