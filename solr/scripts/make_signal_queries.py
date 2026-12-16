#!/usr/bin/env python3
"""Write the M3 document-signal query folders from the collapse base requests.

Every variant applies document signals (indexed docValues fields) to the collapse
requests through Solr query parsers. They need the reviews_signals core, which adds
film_score_gap and review_sentiment (pipeline/data_signals.py) to the M2 fields.

The constants are round values or come from the collection, not from a search over the
judged needs. The design is not blind, though: exploratory runs on the same five needs
showed that the gap helps Q1 and harms the others, and led to its use on Q1 only. The
intent of each need is also written by hand below, not detected from the query.

Film signal, the audience-critic gap (film_score_gap), through five mechanisms:

  gap_boost   edismax boost: the score of every candidate review is multiplied
  gap_bf      edismax bf: the gap is added to the score
  gap_bq      edismax bq: a constant is added to the films with a large gap
  gap_frange  {!frange} filter: only films with a large gap are kept
  gap_rerank  {!rerank}: the gap_boost multiplier, applied only to the top 200 films

Review quality signals, on every need (review quality is not tied to an intent):

  quality_kind    full texts over short critic quotes (text_kind)
  quality_critic  reviews by top critics (top_critic)
  quality_length  longer reviews (word_count, logarithmic)
  quality_all     the three together
  quality_bq      the three together, added with bq (text_kind, top_critic) and bf (word_count)
  quality_frange  {!frange} filter: only reviews of at least 50 words

Review rating signal (the normalised review score), with the polarity that the
intent of each need asks for:

  rating          only on the needs with a polarity
  rating_all      high ratings on every need (a generic "well-rated" prior)

Review sentiment signal (review_sentiment), used in the same way as the rating:

  sentiment          only on the needs with a polarity
  sentiment_all      positive reviews on every need

The gap factor ranges from 0.51 to 1.70, each quality factor from 1 to 1.46 (2.28
for the three together) and each rating factor from 0.75 to 1.25, so a signal
reorders films whose text scores are close but cannot lift a film whose reviews
barely match.
"""

import argparse
import copy
import glob
import json
from pathlib import Path

# Intent of each information need, from the categories of the M2 report
INTENTS = {
    "0001": "disagreement",          # audiences liked the film although critics disliked it
    "0002": "themes",                # films about coping with grief and loss
    "0003": "strengths_weaknesses",  # great acting but slow pacing
    "0004": "audience_perspective",  # films where the audience found the story confusing
    "0005": "plot_setting",          # film set in an isolated and hostile environment
}

GAP = "film_score_gap"
# 1 + gap/100: the gap ranges from -49 to +70 points, so the factor ranges from 0.51 to 1.70
GAP_MULTIPLIER = f"add(1,div({GAP},100))"
# M1/M2 data analysis: audiences and critics disagree when the scores are 25 or more points apart
FRANGE_GAP = 25
RERANK_DOCS = 200
# bf and bq add to the score, so they need a scale: at a BM25 score of 15, about the middle of
# the M2 top 30, they change the score as much as the multipliers do
TYPICAL_SCORE = 15
# Solr turns negative function scores into 0, so the gap (at least -49) is shifted to stay positive
GAP_SHIFT = 50
GAP_INTENTS = {"disagreement"}

# Binary quality signals give a 25% bonus; length gives 1 + log10(words)/10 (1.0 to 1.46)
QUALITY = {
    "kind": "if(termfreq(text_kind,'full'),1.25,1)",
    "critic": "if(termfreq(top_critic,'true'),1.25,1)",
    "length": "add(1,div(log(max(word_count,1)),10))",
}

QUALITY_BONUS = 0.25 * TYPICAL_SCORE
MIN_WORDS = 50  # the longest critic quote has 53 words, so this removes nearly every quote

# The review score is stored in a field called "score": read it with field(score).
# Each factor ranges from 0.75 to 1.25; reviews without a score keep a factor of 1.
RATING = "field(score)"
# 5th and 95th percentiles of review_sentiment in the collection, mapped to 0 and 1
SENTIMENT_LOW, SENTIMENT_HIGH = 0.33, 0.88
SENTIMENT = (f"min(1,max(0,div(sub(review_sentiment,{SENTIMENT_LOW}),"
             f"{round(SENTIMENT_HIGH - SENTIMENT_LOW, 4)})))")
POLARITY = {
    "positive": "add(0.75,mul(0.5,{value}))",       # high values
    "negative": "sub(1.25,mul(0.5,{value}))",       # low values
    "mixed": "sub(1.25,abs(sub({value},0.5)))",     # middle values: praise and complaint
}
RATING_POLARITY = {
    "disagreement": "positive",          # audience reviews that defend the film
    "strengths_weaknesses": "mixed",     # praise for the acting, complaint about the pace
    "audience_perspective": "negative",  # a complaint: the story is confusing
}


def rating_factor(polarity):
    return f"if(exists({RATING}),{POLARITY[polarity].format(value=RATING)},1)"


def sentiment_factor(polarity):
    return f"if(exists(review_sentiment),{POLARITY[polarity].format(value=SENTIMENT)},1)"


def add_boost(query, function):
    query["params"]["boost"] = function


def gap_boost(query):
    add_boost(query, GAP_MULTIPLIER)


def gap_bf(query):
    query["params"]["bf"] = f"product({TYPICAL_SCORE / 100},add({GAP},{GAP_SHIFT}))"


def gap_bq(query):
    query["params"]["bq"] = f"{GAP}:[{FRANGE_GAP} TO *]^={QUALITY_BONUS}"


def quality_bq(query):
    query["params"]["bq"] = [f"text_kind:full^={QUALITY_BONUS}", f"top_critic:true^={QUALITY_BONUS}"]
    query["params"]["bf"] = f"product({TYPICAL_SCORE / 10},log(max(word_count,1)))"


def add_filter(query, new_filter):
    collapse = query["filter"].pop()  # keep {!collapse} as the last filter
    query["filter"] += [new_filter, collapse]


def gap_rerank(query):
    query["params"]["rq"] = (
        f"{{!rerank reRankQuery=$rqq reRankDocs={RERANK_DOCS} reRankWeight=1 reRankOperator=multiply}}"
    )
    query["params"]["rqq"] = f"{{!func}}{GAP_MULTIPLIER}"


def gap_frange(query):
    add_filter(query, f"{{!frange l={FRANGE_GAP}}}{GAP}")


def variants():
    """Yield (folder, function(stem, query)) for every setup."""
    for name, apply in (("boost", gap_boost), ("bf", gap_bf), ("bq", gap_bq),
                        ("frange", gap_frange), ("rerank", gap_rerank)):
        yield f"gap_{name}", lambda stem, q, apply=apply: apply(q) if INTENTS.get(stem) in GAP_INTENTS else None
        yield f"gap_{name}_all", lambda stem, q, apply=apply: apply(q)

    for name, function in QUALITY.items():
        yield f"quality_{name}", lambda stem, q, function=function: add_boost(q, function)
    yield "quality_all", lambda stem, q: add_boost(q, f"product({','.join(QUALITY.values())})")

    yield "quality_bq", lambda stem, q: quality_bq(q)
    yield "quality_frange", lambda stem, q: add_filter(q, f"{{!frange l={MIN_WORDS}}}word_count")

    def by_polarity(factor):
        def apply(stem, query):
            polarity = RATING_POLARITY.get(INTENTS.get(stem))
            if polarity:
                add_boost(query, factor(polarity))
        return apply

    yield "rating", by_polarity(rating_factor)
    yield "rating_all", lambda stem, q: add_boost(q, rating_factor("positive"))
    yield "sentiment", by_polarity(sentiment_factor)
    yield "sentiment_all", lambda stem, q: add_boost(q, sentiment_factor("positive"))


def write(query, path):
    with open(path, "w", newline="\n") as handle:
        json.dump(query, handle, indent=4)
        handle.write("\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--base", type=Path, default=Path("queries/collapse"))
    parser.add_argument("--out", type=Path, default=Path("queries"))
    args = parser.parse_args()

    base = {Path(f).stem: json.load(open(f)) for f in sorted(glob.glob(args.base.joinpath("*.json").as_posix()))}
    for folder, apply in variants():
        out = args.out / folder
        out.mkdir(parents=True, exist_ok=True)
        for stem, query in base.items():
            query = copy.deepcopy(query)
            apply(stem, query)
            write(query, out / f"{stem}.json")
        print(f"{out}: {len(base)} requests")
