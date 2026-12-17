# PRevIews

PRevIews is a local film discovery site backed by the M2 improved Solr core (`reviews_improved`). Choose Catarina, Sara, João or Tiago, search by a film mood or story, and mark results “For me” or “Not for me”. The site stores feedback in `feedback/feedback.json` and uses it to tune later searches. This file is shared through Git so teammates can contribute votes and run the same consensus evaluation. Commit and push updated votes, then teammates pull them before evaluating. Avoid editing the file on multiple machines at the same time; the latest Git version wins if concurrent edits conflict.

## Start

From the repository root, start the existing Solr container and wait for the already-indexed improved core:

```sh
cd solr
docker compose up -d
timeout 120 bash -c 'until curl -sf http://localhost:8983/solr/reviews_improved/admin/ping > /dev/null; do sleep 2; done'
```

Run `make improved` only for the initial index build (or when intentionally rebuilding the index). It uploads the full review collection and can take several minutes; do not rerun it just to start Solr.

Then, in another terminal, launch the app:

```sh
cd feedback
python3 app.py
```

Open http://127.0.0.1:8000. Set `SOLR_URL`, `SOLR_CORE`, `FEEDBACK_HOST`, or `FEEDBACK_PORT` before launching to use a different local Solr endpoint, core, host, or port.

## Movie posters

The collection has IMDb IDs but no poster art. To create a local map of poster paths, request a TMDB API Read Access Token in your TMDB account settings, then run:

```sh
export TMDB_ACCESS_TOKEN='your-read-access-token'
python3 feedback/fetch_posters.py
```

The lookup uses the IMDb IDs to find matching TMDB movies and saves only poster paths in the ignored `feedback/posters.json` file. It resumes from that cache if interrupted. Add `--limit 30` for a quick sample. The app loads poster images from TMDB only when a result has a matching poster; other films keep the built-in artwork. Poster files are not downloaded into the project. The TMDB access token stays in your shell and is never sent to the browser. The site includes TMDB attribution in its footer; see [TMDB's API FAQ](https://developer.themoviedb.org/docs/faq).

## Prototype behavior

- Search sends the query to Solr using the improved M2 eDisMax fields, phrase boosts, minimum-match setting and English filter.
- The "Document signal" menu applies one signal to the search; it is off by default, which keeps the ranking above. "Audience liked it more than critics" keeps only films whose audience score is at least 25 points above the Tomatometer and shows both scores. "Favour mixed reviews" and "Favour low-rated reviews" multiply the score of each review by a factor from 0.75 to 1.25, taken from its rating. Reviews without a rating are not changed. The signal is the searcher's choice and is not detected from the query.
- Each profile can have one like or dislike per normalized query and film. Punctuation and repeated whitespace are normalized both for Solr retrieval and feedback matching, so adding a final period keeps the same ranking and feedback. Choosing the other vote replaces it; clicking the selected vote again removes it from `feedback.json`. The buttons show a strong selected state and a save/removal message. On the next search for that same query, terms from up to five query-matching English reviews for each liked/disliked film are used: liked terms receive positive Solr boosts, while disliked terms lower matching candidates' scores in a local reranking step.
- Shared feedback is counted across profiles for the same query. A film with at least three votes and at least 70% likes receives a shared film boost.
- The page displays film details, a matching review excerpt with an option to read the full review, the user's current vote and a shared-consensus badge. It shows the IMDb rating but omits critics' and audience scores, except with the audience and critics signal.
- Film results show the poster alongside the film synopsis, an audience review summary when available, genres, ratings and directors. Query words are highlighted in the synopsis, and Solr highlights matches from review text, review summaries or critic quotes so the page can show which review field matched; they are not a complete explanation of the ranking score. Expanding a review leaves the highlighted matching excerpt visible above the full text.
- When `feedback/posters.json` exists, result cards show matching TMDB posters and keep the green artwork as a fallback.

This is an experimental local prototype. The four profiles are labels rather than accounts, so they do not provide authentication or privacy between participants.

## Evaluate feedback (four-member holdout)

Collect real likes/dislikes through the interface first. The evaluation uses the feedback from three profiles to build the shared signal, then evaluates the fourth profile. Run it once per held-out profile so every member gets a per-user result:

```sh
python3 solr/scripts/evaluate_feedback.py --held-out Catarina
python3 solr/scripts/evaluate_feedback.py --held-out Sara
python3 solr/scripts/evaluate_feedback.py --held-out João
python3 solr/scripts/evaluate_feedback.py --held-out Tiago
```

The script compares the M2 improved ranking, that member's personal feedback, and consensus from the other three profiles. Terms from liked/disliked films are taken from the five query-matching English reviews with the highest Solr scores. It uses each member's relevance judgements from `data/judging/personal_qrels/<profile>/<query-id>.txt`, with one relevant IMDb film ID per line. For example, put the held-out member's judgements for query `0001` in `data/judging/personal_qrels/Catarina/0001.txt`. These should be independent relevance assessments, not copied from the like/dislike votes. The script excludes all films already voted on for that query from both the ranking and the metric's relevant set, to avoid scoring on feedback used to build a ranking. MAP is the mean AP across queries; P@10 and R@30 are also reported. Per-query output and the macro average are written to a profile-specific `data/judging/feedback_results_<profile>.json` file (ignored local data).

The shared threshold counts votes from distinct profile/film/query records in the feedback store; each profile can cast only one current vote per film and query. With three training profiles, a shared film normally needs all three to like it to reach 70%. Record how many profiles and votes contributed when discussing results; four profiles make this a preliminary experiment, not broad evidence.
