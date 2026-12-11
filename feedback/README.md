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

## Prototype behavior

- Search sends the query to Solr using the improved M2 eDisMax fields, phrase boosts, minimum-match setting and English filter.
- Like and Skip judgements are stored per profile, normalized query and film. On the next search for that same query, terms from up to five English review documents for each judged film are added as positive or negative boost queries.
- Shared feedback is counted across profiles for the same query. A film with at least three votes and at least 70% likes receives a shared film boost.
- The page displays film details, a review excerpt, the user's current vote and a shared-consensus badge.

This is an experimental interface and local prototype, not an evaluation harness. The feedback store is ignored by Git. The four profiles are labels rather than accounts.
