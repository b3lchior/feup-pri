# PRevIews

PRevIews is a local film discovery site backed by the M2 improved Solr core (`reviews_improved`). Choose Catarina, Sara, João or Tiago, search by a film mood or story, and mark results “For me” or “Not for me”. The site stores feedback locally in `feedback/feedback.json` and uses it to tune later searches.

## Start

From the repository root, start the improved Solr core if it is not already indexed:

```sh
cd solr
make improved
```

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
- Like and Skip judgements are stored per profile, normalized query and film. On the next search for that same query, terms from up to five English review documents for each judged film are added as positive or negative boost queries.
- Shared feedback is counted across profiles for the same query. A film with at least three votes and at least 70% likes receives a shared film boost.
- The page displays film details, a matching review excerpt with an option to read the full review, the user's current vote and a shared-consensus badge. It shows the IMDb rating but omits critics' and audience scores, except with the audience and critics signal.
- Film results show the poster alongside the film synopsis, an audience review summary when available, genres, ratings and directors. Query words are highlighted in the synopsis, and Solr highlights matches from review text, review summaries or critic quotes so the page can show which review field matched; they are not a complete explanation of the ranking score. Expanding a review leaves the highlighted matching excerpt visible above the full text.
- When `feedback/posters.json` exists, result cards show matching TMDB posters and keep the green artwork as a fallback.

This is an experimental interface and local prototype, not an evaluation harness. The feedback store is ignored by Git. The four profiles are labels rather than accounts.
