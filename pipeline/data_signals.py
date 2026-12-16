"""Add the derived document signals of Milestone 3 to the review documents.

  film_score_gap     audience score minus Tomatometer of the film (points)
  review_sentiment   VADER sentiment of the review text, from 0 (negative) to 1 (positive)

The sentiment is the mean over the sentences of the review: the VADER score of a whole
text saturates near -1 or 1 as the text grows. Reviews not in English get no sentiment.
It is checked against the verdicts and scores that the sources give.
"""

import json
import re
from multiprocessing import Pool

import pandas as pd
from vaderSentiment.vaderSentiment import SentimentIntensityAnalyzer

DOCUMENTS = "../data/documents"
SENTENCE_END = re.compile(r"(?<=[.!?])\s+|\n+")
analyzer = None


def start_worker():
    global analyzer
    analyzer = SentimentIntensityAnalyzer()


def sentiment(text):
    sentences = [s for s in SENTENCE_END.split(text) if re.search(r"\w", s)]
    if not sentences:
        return None
    mean = sum(analyzer.polarity_scores(s)["compound"] for s in sentences) / len(sentences)
    return round((mean + 1) / 2, 4)


def add_signals(line):
    review = json.loads(line)
    audience, critics = review.get("film_audience_score"), review.get("film_tomatometer")
    signals = {}
    if audience is not None and critics is not None:
        signals["film_score_gap"] = int(audience) - int(critics)
    if review["language"] == "en":
        value = sentiment(review["text"])
        if value is not None:
            signals["review_sentiment"] = value
    line = line.rstrip()
    if signals:
        line = line[:-1] + "," + json.dumps(signals, separators=(",", ":"))[1:]
    return line, (review["perspective"], review["text_kind"], review.get("verdict"), review.get("score"),
                  signals.get("review_sentiment"), signals.get("film_score_gap"))


def auc(positive, negative):
    """Probability that a positive review has a higher sentiment than a negative one."""
    ranks = pd.concat([positive, negative]).rank()
    n, m = len(positive), len(negative)
    return (ranks.iloc[:n].sum() - n * (n + 1) / 2) / (n * m)


def write_stats(reviews, path):
    rows = [("documents", len(reviews)), ("with film_score_gap", int(reviews["gap"].notna().sum())),
            ("with review_sentiment", int(reviews["sentiment"].notna().sum()))]
    known = reviews[reviews["sentiment"].notna()]
    for kind in ("quote", "full"):
        critics = known[(known["perspective"] == "critic") & (known["kind"] == kind)]
        rows.append((f"critic {kind}: AUC fresh against rotten", round(auc(
            critics.loc[critics["verdict"] == "fresh", "sentiment"],
            critics.loc[critics["verdict"] == "rotten", "sentiment"]), 3)))
    audience = known[known["perspective"] == "audience"]
    rows.append(("audience: AUC score >= 0.7 against score <= 0.4", round(auc(
        audience.loc[audience["score"] >= 0.7, "sentiment"], audience.loc[audience["score"] <= 0.4, "sentiment"]), 3)))
    scored = known[known["score"].notna()]
    rows.append(("Spearman correlation of sentiment and score", round(
        scored["sentiment"].rank().corr(scored["score"].astype(float).rank()), 3)))
    stats = pd.DataFrame(rows, columns=["measure", "value"])
    stats.to_csv(path, index=False)
    print(stats.to_string(index=False))


if __name__ == "__main__":
    rows = []
    with open(f"{DOCUMENTS}/reviews.jsonl", encoding="utf-8", newline="\n") as source, \
            open(f"{DOCUMENTS}/reviews_signals.jsonl", "w", encoding="utf-8", newline="\n") as target, \
            Pool(initializer=start_worker) as pool:
        for line, row in pool.imap(add_signals, source, chunksize=200):
            target.write(line + "\n")
            rows.append(row)
    write_stats(pd.DataFrame(rows, columns=["perspective", "kind", "verdict", "score", "sentiment", "gap"]),
                f"{DOCUMENTS}/signals_stats.csv")
