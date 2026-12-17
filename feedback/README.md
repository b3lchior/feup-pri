# PRevIews

PRevIews is a local film discovery site that ranks films with the final system of M3: the M2 improved Solr core (`reviews_improved`) fused with semantic search over review chunks (`semantic_chunks`). Choose Catarina, Sara, João, Tiago, or Random visitor; search by a film mood or story and mark results “For me” or “Not for me”. Random visitor gets a persistent anonymous ID in that browser. The site stores feedback in `feedback/feedback.json` and uses it to tune later searches. This file is shared through Git so teammates can contribute votes and run the same consensus evaluation. Commit and push updated votes, then teammates pull them before evaluating. Avoid editing the file on multiple machines at the same time; the latest Git version wins if concurrent edits conflict.

## Start

From the repository root, start the existing Solr container and wait for the already-indexed improved core:

```sh
cd solr
docker compose up -d
timeout 120 bash -c 'until curl -sf http://localhost:8983/solr/reviews_improved/admin/ping > /dev/null; do sleep 2; done'
```

Run `make improved` and `make index-semantic` only for the initial index build (or when intentionally rebuilding the index; see `solr/README.md`). They upload the full review collection and its vectors and take several minutes; do not rerun them just to start Solr.

Then, in another terminal, launch the app with the repository's Python environment, which has `sentence-transformers` (`make requirements` in `solr/`):

```sh
source .venv/bin/activate
cd feedback
python3 app.py
```

Open http://127.0.0.1:8000. The first search loads the embedding model (downloaded once into `~/.cache/huggingface`) and reads the vectors from disk, so it can take about 30 seconds; later searches take a few seconds. Set `SOLR_URL`, `SOLR_CORE`, `SEMANTIC_CORE`, `FEEDBACK_HOST`, or `FEEDBACK_PORT` before launching to use a different local Solr endpoint, core, semantic core, host, or port. Without the semantic core or `sentence-transformers`, the site says so and shows the keyword matches only.

## Movie posters

The collection has IMDb IDs but no poster art. To create a local map of poster paths, request a TMDB API Read Access Token in your TMDB account settings, then run:

```sh
export TMDB_ACCESS_TOKEN='your-read-access-token'
python3 feedback/fetch_posters.py
```

The lookup uses the IMDb IDs to find matching TMDB movies and saves only poster paths in `feedback/posters.json`, which is committed so the site shows posters without a token. It resumes from that cache if interrupted. Add `--limit 30` for a quick sample. The app loads poster images from TMDB only when a result has a matching poster; other films keep the built-in artwork. Poster files are not downloaded into the project. The TMDB access token stays in your shell and is never sent to the browser. The site includes TMDB attribution in its footer; see [TMDB's API FAQ](https://developer.themoviedb.org/docs/faq).

## Prototype behavior

- Search sends the query to Solr using the improved M2 eDisMax fields, phrase boosts, minimum-match setting and English filter, and keeps the 200 best films (each ranked by its best review).
- The "Ranking" menu chooses how films are ranked. "Keywords and meaning (final system)", the default, also embeds the query with `all-MiniLM-L6-v2` and asks the `semantic_chunks` core for the 5,000 review passages nearest to it; each film counts once, by its nearest passage, and the first 200 films are kept. The two lists are fused by reciprocal rank fusion, with weight 2 for the keyword list and 1 for the semantic one (k = 60), as in `solr/scripts/final_eval.py`. For the five evaluated information needs, with the same filters, the site returns the same top 30 films as the evaluated final system, 148 of the 150 at the same rank (Solr's kNN search is approximate; the evaluation used an exact one). A film found only by semantic search shows the passage that matched, with the full review behind "Read full review". "Keywords only (M2)" shows the keyword list alone.
- The "Reviews by" menu searches the reviews of everyone, of audiences only or of critics only, in both lists (the evaluated request for "films where the audience found the story confusing" uses audience reviews only).
- The "Document signal" menu applies one signal to the search; it is off by default. "Audience liked it more than critics" keeps only films whose audience score is at least 25 points above the Tomatometer, in both lists, and shows both scores; with the final ranking this is the final system evaluated for the first information need. "Favour mixed reviews" and "Favour low-rated reviews" multiply the score of each review in the keyword list by a factor from 0.75 to 1.25, taken from its rating. Reviews without a rating are not changed. The signal is the searcher's choice and is not detected from the query.
- Each profile can have one like or dislike per normalized query and film. Punctuation and repeated whitespace are normalized both for Solr retrieval and feedback matching, so adding a final period keeps the same ranking and feedback. Choosing the other vote replaces it; clicking the selected vote again removes it from `feedback.json`. The buttons show a strong selected state and a save/removal message. On the next search for that same query, at most four terms from liked-film reviews that are not already in the query receive small positive Solr boosts, so similar films can rise. Likes do not directly boost the liked film itself. Disliked films receive a strong direct score penalty, and matching terms from their reviews also lower candidate scores during reranking. Feedback changes the keyword list, before it is fused, so with the final ranking a disliked film can still appear through the semantic list.
- Shared feedback is counted across profiles for the same query. A film with at least three votes and at least 70% likes receives a modest shared film boost in the keyword list; this can help its position without fixing it at the top. A film meeting the same threshold for dislikes receives a shared score penalty in the keyword list.
- The page displays film details, a matching review excerpt with an option to read the full review, the user's current vote and a shared-consensus badge. It shows the IMDb rating but omits critics' and audience scores, except with the audience and critics signal.
- Film results show the poster alongside the film synopsis, an audience review summary when available, genres, ratings and directors. Query words are highlighted in the synopsis, and Solr highlights matches from review text, review summaries or critic quotes so the page can show which review field matched; they are not a complete explanation of the ranking score. Expanding a review leaves the highlighted matching excerpt visible above the full text.
- When `feedback/posters.json` exists, result cards show matching TMDB posters and keep the green artwork as a fallback.

This is an experimental local prototype. The four profiles are labels rather than accounts, so they do not provide authentication or privacy between participants.

## Evaluate feedback (four-member holdout)

Collect real likes/dislikes through the interface first. The evaluation uses the feedback from three profiles to build the shared signal, then evaluates the fourth profile. With Solr running, `make evaluate-feedback` in `solr/` runs it once per held-out profile on the shared labels in `solr/qrels` and writes `solr/results/feedback/<member>.json` and `summary.md`. To run one profile by hand:

```sh
python3 solr/scripts/evaluate_feedback.py --held-out Catarina
```

The script compares the M2 improved ranking, that member's personal feedback, the two halves of it alone (liked-term boosts only, disliked-term penalty only), and consensus from the other three profiles. It measures feedback on the M2 keyword ranking, not on the fused final system. Terms from liked/disliked films are taken from the five query-matching English reviews with the highest Solr scores. It uses each member's relevance judgements from `data/judging/personal_qrels/<profile>/<query-id>.txt`, with one relevant IMDb film ID per line. For example, put the held-out member's judgements for query `0001` in `data/judging/personal_qrels/Catarina/0001.txt`. These should be independent relevance assessments, not copied from the like/dislike votes. The script excludes the held-out member's own feedback films from rankings and relevant sets; training members' votes remain eligible so shared boosts and penalties can be evaluated. MAP is the mean AP across queries; P@10 and R@30 are also reported. Per-query output and the macro average are written to a profile-specific `data/judging/feedback_results_<profile>.json` file (ignored local data).

If member-specific relevance judgements are not ready, the existing pooled M2 qrels can be used for an explicitly exploratory comparison by adding `--qrels solr/qrels --pooled-qrels` to each command. These shared labels do not measure each user's personal relevance, so report them as pooled-query results rather than personalized effectiveness. Add `--judged solr/judged` to count the films in each top 30 that nobody judged; they count as not relevant.

### Results (shared labels, 99 votes)

| Run | MAP | P@10 | R@30 |
|---|---|---|---|
| M2, no feedback | 0.181 | 0.535 | 0.313 |
| Personal feedback, as on the site | 0.110 | 0.375 | 0.215 |
| Liked-term boosts only | 0.177 | 0.540 | 0.306 |
| Disliked-term penalty only | 0.111 | 0.385 | 0.210 |
| Shared consensus of the other three | 0.187 | 0.540 | 0.302 |

Means over the four held-out members (`solr/results/feedback/summary.md`). The disliked-term penalty causes the whole drop: the terms taken from disliked films are mostly common words ("not", "one", "all", "just", "like"), so it lowers almost every review, longer ones most, and brings in 38 to 58 unjudged films per member. Even if every unjudged film in the top 10 were relevant, its P@10 would only reach M2's. Liked-term boosts change little, and the shared consensus helps slightly, mostly on "film set in an isolated and hostile environment".

The shared threshold counts votes from distinct profile/film/query records in the feedback store; each profile can cast only one current vote per film and query. With three training profiles, a shared film normally needs all three to like it to reach 70%. Record how many profiles and votes contributed when discussing results; four profiles make this a preliminary experiment, not broad evidence.
