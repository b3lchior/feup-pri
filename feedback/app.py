#!/usr/bin/env python3
"""Small local web app for the M3 relevance feedback prototype."""

from __future__ import annotations

import json
import os
import re
import threading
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
SEMANTIC_CORE = os.environ.get("SEMANTIC_CORE", "semantic_chunks")
SEMANTIC_MODEL = os.environ.get("SEMANTIC_MODEL", "sentence-transformers/all-MiniLM-L6-v2")
# The final system of M3 (solr/scripts/final_eval.py): reciprocal rank fusion of the top 200 films of
# the lexical ranking (weight 2) and of semantic search over review chunks (weight 1), with k = 60.
RRF_K = 60
FUSION_DEPTH = 200
LEXICAL_WEIGHT = 2
SEMANTIC_WEIGHT = 1
# Nearest chunks the kNN query collects before they are grouped into films: enough for 200 films, and
# deep enough that Solr's approximate search returns the films the evaluated (exact) search found.
KNN_TOP_K = int(os.environ.get("KNN_TOP_K", "5000"))
# The first semantic search reads the vectors from disk; later ones are faster.
SEMANTIC_TIMEOUT = 120
RANKINGS = ("final", "lexical")
PERSPECTIVES = {"audience": "perspective:audience", "critic": "perspective:critic"}
REVIEW_FIELDS = "id,film_imdb_id,film_title,film_year,film_genres,film_tomatometer,film_audience_score,film_imdb_rating,perspective,score,text,summary"
# The improved request of M2 (solr/queries/improved/), with films collapsed to their best review.
LEXICAL_PARAMS = {"defType": "edismax", "qf": "text summary^2 quote^2 film_plot_summary",
                  "pf2": "text^2 summary^4 quote^4", "ps2": "2", "pf3": "text^2 summary^4 quote^4",
                  "ps3": "2", "mm": "2<-25% 9<-3"}
COLLAPSE = "{!collapse field=film_imdb_id}"
HIGHLIGHT = {"fl": REVIEW_FIELDS, "hl": "true", "hl.fl": "text,summary,quote", "hl.method": "unified", "hl.snippets": 2,
             "hl.fragsize": 260, "hl.tag.pre": "<em>", "hl.tag.post": "</em>", "hl.encoder": "html"}
STOP = set("a an and are as at be been but by can for from had has have he her hers him his i if in into is it its me my of on or our she that the their them then there they this to too us was we were what when where which who will with you your film movie review reviews about although critics audience audiences liked dislike".split())
TOKEN = re.compile(r"[a-z][a-z']{2,}")

# Document signals a search can opt into, with the functions evaluated in
# solr/scripts/make_signal_queries.py. The gap is computed here from the two film
# scores (the same value as film_score_gap), so the M2 core is enough. A missing score counts as 0 in
# the function, so the filter also requires a Tomatometer. Filters apply to both rankings, boosts to
# the lexical one. The review rating is stored in a field called "score", hence field(score).
SIGNALS = {
    "audience_gap": {"filter": ["{!frange l=25}sub(film_audience_score,film_tomatometer)", "film_tomatometer:[* TO *]"]},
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


def solr(params, core=SOLR_CORE, timeout=20):
    data = json.dumps(params).encode()
    req = Request(f"{SOLR_URL}/{core}/select", data=data,
                  headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urlopen(req, timeout=timeout) as response:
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


def downrank_disliked(docs, terms, film_ids, shared_disliked_ids):
    if not terms and not film_ids and not shared_disliked_ids:
        return docs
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


_encoder = None
_encoder_lock = threading.Lock()


def encode(query):
    """Embed the query with the model of the semantic cores (loaded on the first search)."""
    global _encoder
    with _encoder_lock:
        if _encoder is None:
            from sentence_transformers import SentenceTransformer
            _encoder = SentenceTransformer(SEMANTIC_MODEL)
    return _encoder.encode(query, normalize_embeddings=True).tolist()


def semantic_films(query, filters):
    """The films nearest to the query, best first, each with its nearest chunk.

    Solr returns the nearest chunks and the first chunk of each film is kept here, which gives the same
    films as grouping by film: Solr's grouping takes seconds on a kNN query, this takes milliseconds.
    Only docValues fields are read."""
    vector = ",".join(f"{x:.6f}" for x in encode(query))
    result = solr({"query": f"{{!knn f=vector topK={KNN_TOP_K}}}[{vector}]", "filter": filters,
                   "fields": "id,film_imdb_id,parent_id,score", "params": {"rows": KNN_TOP_K}},
                  core=SEMANTIC_CORE, timeout=SEMANTIC_TIMEOUT)
    films = {}
    for chunk in result.get("response", {}).get("docs", []):
        films.setdefault(chunk["film_imdb_id"], chunk)
        if len(films) == FUSION_DEPTH:
            break
    return films


def fuse(*rankings):
    scores = Counter()
    for films, weight in rankings:
        for rank, film in enumerate(list(films)[:FUSION_DEPTH], start=1):
            scores[film] += weight / (RRF_K + rank)
    return sorted(scores, key=lambda film: (-scores[film], film))


def docs_by_id(ids, fields, core=SOLR_CORE):
    if not ids:
        return {}
    result = solr({"query": "*:*", "filter": [f"id:({' OR '.join(quote_solr(i) for i in ids)})"],
                   "fields": fields, "params": {"rows": len(ids)}}, core=core)
    return {doc["id"]: doc for doc in result.get("response", {}).get("docs", [])}


def semantic_results(films, nearest):
    """Cards for the films only semantic search found: the passage that matched, with its review.

    A few passages come from the film's plot summary instead of a review."""
    chunks = [nearest[film] for film in films]
    texts = docs_by_id([chunk["id"] for chunk in chunks], "id,chunk_text", core=SEMANTIC_CORE)
    reviews = docs_by_id([chunk["parent_id"] for chunk in chunks], REVIEW_FIELDS)
    results = {}
    for film, chunk in zip(films, chunks):
        passage = texts.get(chunk["id"], {}).get("chunk_text", "")
        review = reviews.get(chunk["parent_id"])
        catalog = FILM_CATALOG.get(film, {})
        doc = dict(review) if review else {
            "id": chunk["parent_id"], "film_imdb_id": film, "film_title": catalog.get("title", film),
            "film_year": catalog.get("year"), "film_tomatometer": catalog.get("tomatometer"),
            "film_audience_score": catalog.get("audience_score"), "film_imdb_rating": catalog.get("imdb_rating"),
            "text": passage, "byline": "Plot summary · a passage with a similar meaning"}
        doc["semantic_passage"] = passage
        results[film] = doc
    return results


def search(payload):
    query = str(payload.get("query", "")).strip()
    user = str(payload.get("user", "Guest")).strip() or "Guest"
    if not query:
        raise ValueError("Enter a search description first.")
    signal = str(payload.get("signal") or "").strip()
    if signal and signal not in SIGNALS:
        raise ValueError("Unknown document signal.")
    ranking = str(payload.get("ranking") or "final").strip()
    if ranking not in RANKINGS:
        raise ValueError("Unknown ranking.")
    perspective = str(payload.get("perspective") or "").strip()
    if perspective and perspective not in PERSPECTIVES:
        raise ValueError("Unknown review perspective.")
    query = normalize_query(query)
    if not query:
        raise ValueError("Enter some words to search for.")
    feedback = load_feedback()
    normalized = query
    personal = [r for r in feedback if r.get("user") == user and normalize_query(r.get("query", "")) == normalized]
    liked = [r["film_id"] for r in personal if r.get("vote") == "like"]
    disliked = [r["film_id"] for r in personal if r.get("vote") == "dislike"]
    query_terms = set(TOKEN.findall(query.lower()))
    liked_terms = [term for term in terms_for_films(liked, query) if term not in query_terms][:4]
    disliked_terms = terms_for_films(disliked, query)

    votes = defaultdict(list)
    for row in feedback:
        if normalize_query(row.get("query", "")) == normalized:
            votes[row.get("film_id")].append(row.get("vote"))
    consensus = []
    shared_disliked = []
    for film_id, choices in votes.items():
        likes = choices.count("like")
        dislikes = choices.count("dislike")
        if len(choices) >= 3 and likes / len(choices) >= 0.70:
            consensus.append(film_id)
        elif len(choices) >= 3 and dislikes / len(choices) >= 0.70:
            shared_disliked.append(film_id)

    boosts = [f"text:{quote_solr(term)}^0.2" for term in liked_terms]
    boosts += [f"film_imdb_id:{quote_solr(fid)}^1.0" for fid in consensus]
    filters = ["language:en"]
    if perspective:
        filters.append(PERSPECTIVES[perspective])
    if signal:
        filters += SIGNALS[signal].get("filter", [])
    lexical_params = dict(LEXICAL_PARAMS)
    if boosts:
        lexical_params["bq"] = boosts
    if signal and "boost" in SIGNALS[signal]:
        lexical_params["boost"] = SIGNALS[signal]["boost"]

    # Rank the films by their best review. Collapsing by film gives the same films in the same order as
    # the grouped request that was evaluated, much faster. Dislikes need the text of each best review.
    ranked = solr({"query": query, "fields": "film_imdb_id,score" + (",text" if disliked_terms else ""),
                   "filter": filters + [COLLAPSE], "params": lexical_params | {"rows": FUSION_DEPTH}})
    lexical = [doc["film_imdb_id"] for doc in downrank_disliked(ranked.get("response", {}).get("docs", []),
                                                                 disliked_terms, disliked, shared_disliked)]
    order, nearest, notice = lexical, {}, ""
    if ranking == "final":
        try:
            nearest = semantic_films(query, filters)
            order = fuse((lexical, LEXICAL_WEIGHT), (nearest, SEMANTIC_WEIGHT))
        except Exception as exc:
            ranking, nearest = "lexical", {}
            reason = (str(exc).splitlines() or [type(exc).__name__])[0][:100]
            notice = (f"Semantic search is not available, so these are keyword matches only. Check that Solr has "
                      f"the {SEMANTIC_CORE} core and that sentence-transformers is installed. ({reason})")
    order = order[:30]

    # Details of the films shown: the best review of each keyword match, with highlights.
    keyword_set = set(lexical)
    keyword_films = [film for film in order if film in keyword_set]
    result = solr({"query": query, "fields": REVIEW_FIELDS,
                   "filter": filters + [COLLAPSE, f"film_imdb_id:({' OR '.join(quote_solr(f) for f in keyword_films)})"],
                   "params": lexical_params | HIGHLIGHT | {"rows": len(keyword_films)}}) if keyword_films else {}
    shown = {doc["film_imdb_id"]: doc for doc in result.get("response", {}).get("docs", [])}
    shown.update(semantic_results([film for film in order if film not in shown and film in nearest], nearest))
    docs = [shown[film] for film in order if film in shown]
    poster_paths = load_posters()
    highlights = result.get("highlighting", {})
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
        if doc.get("semantic_passage"):
            doc["review_parts"] = query_parts(doc["semantic_passage"], query)
            doc["review_match_source"] = "a passage with a similar meaning"
        else:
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
    message = ("Final system: keyword matches fused with semantic matches." if ranking == "final"
               else "M2 eDisMax ranking (keyword matches only).")
    if signal:
        message += " A document signal is applied."
    if boosts or disliked or shared_disliked:
        message += " Your feedback and qualifying shared consensus adjust the keyword matches."
    return {"results": docs, "signal": signal, "ranking": ranking, "perspective": perspective,
            "feedback_count": len(personal), "personal_terms": liked_terms + disliked_terms,
            "consensus_count": len(consensus), "shared_disliked_count": len(shared_disliked),
            "active_users": len({r.get("user") for r in feedback}),
            "message": message, "notice": notice}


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
            self.send_json(200, {"users": ["Catarina", "Sara", "João", "Tiago", "Random visitor"]})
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
    print(f"Feedback prototype: http://{address}:{port} (Solr: {SOLR_URL}/{SOLR_CORE}, semantic core {SEMANTIC_CORE})")
    ThreadingHTTPServer((address, port), Handler).serve_forever()
