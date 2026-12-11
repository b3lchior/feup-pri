# Solr retrieval (Milestones 2 and 3)

Four retrieval configurations over the same 438,629 reviews, run in one Solr 10 container:

| Setup | Core | Schema | Queries |
|---|---|---|---|
| baseline | `reviews` | `baseline_schema.json` (tokenizer, accent folding, lowercase) | `queries/baseline/` |
| analysis only | `reviews_improved` | `improved_schema.json` (adds possessive removal, stopwords, Porter stemming) | `queries/baseline/` |
| improved | `reviews_improved` | `improved_schema.json` | `queries/improved/` (adds field boosts, phrase boosts, minimum match, English-only filter) |
| voting | `reviews_improved` | `improved_schema.json` | `queries/voting/` (the improved requests, with films ranked by the votes of their reviews) |

## Requirements

Docker, `make`, `git`, `gcc`, and the Python environment of the repository (`../.venv`, with `requests`, `matplotlib`, `numpy`). Activate it before running any script: `source ../.venv/bin/activate`.

## Build

```sh
make              # starts Solr, loads baseline_schema.json, indexes ../data/documents/reviews.jsonl into core reviews
make improved     # creates core reviews_improved, loads improved_schema.json and the stopwords, indexes the same file
make trec_eval    # once: downloads and compiles trec_eval into trec_eval/
```

Each index build takes about 2 minutes and about 1 GB under `../data/solr/home`. After changing a schema or the stopword list, rebuild from scratch with `make clean && make && make improved`. Never run `make populate` on an existing index: replaced documents stay in the index until segments merge and distort the scores.

## Queries

Every file in `queries/<setup>/` is a Solr JSON request. The file name is the query id (`0001.json` is query 1) and must match `qrels/0001.txt`. To run one:

```sh
curl -s -X POST -H 'Content-Type: application/json' -d @queries/baseline/0001.json http://localhost:8983/solr/reviews/select
```

Results are grouped by film (`group.field=film_imdb_id`), so each row is one film ranked by its best-matching review.

A request with a `vote` block (`queries/voting/`) is not sent to Solr as it is: `scripts/voting.py` ranks the films by the votes of many reviews instead. It takes the 1,000 best reviews of the same request without grouping and without the plot summary in `qf` (`"reviews": 1000`), and adds the plot summary once per film as one more vote, from a second request on that field alone. A film's score is the mean of its 3 best votes (`"best": 3`), with missing votes counted as 0. The answer has the same shape as a grouped one: one row per film, the film's best review with its fields, and the film's score.

## Judging

`qrels/NNNN.txt` lists, one per line, the `film_imdb_id` of every film judged relevant for query NNNN. Unlisted films count as not relevant, so every film in the top 30 of every setup must be judged.

```sh
make pool     # writes ../data/judging/pool/NNNN.md with the films not judged yet
```

Read a sheet, then add the `film_imdb_id` of every film you judge relevant to `qrels/NNNN.txt`, one per line, with no blank lines. `trec_eval` fails on duplicates, so afterwards run `sort -u qrels/NNNN.txt -o qrels/NNNN.txt`.

The sheets are written to `../data/`, which is git-ignored, because they contain review text.

In Milestone 3 an LLM judged the 217 films that the voting experiment brought into a top 30 (sheets in `../data/judging/voting_pool/`). `qrels_llm/NNNN.tsv` keeps every such judgment with its reason, and the relevant films were added to `qrels/NNNN.txt` like any other judgment. To check the LLM against the group, the films the group had judged for Q2-Q5 were judged again blind (`qrels_llm/blind/`; `seen` = 1 marks films whose label the judge already knew, which are left out). `make agreement` compares them with the group's judgments and writes `results/voting/agreement.tsv`.

## Evaluate

```sh
make evaluate
```

Runs the four configurations, saves `trec_eval.txt` and the precision-recall plots of each in `results/baseline/`, `results/analysis_only/`, `results/improved/` and `results/voting/`, and writes the comparison table and `results/comparison.png`. Run it only after the pool is judged.

```sh
make voting-grid
```

Evaluates every voting rule tried (best review, sum, sum times number of votes, mean of the 3, 5 or 10 best votes, share of the film's reviews that match) with 500, 1,000, 2,000 and 5,000 reviews, against the improved setup, and writes `results/voting/grid.tsv`.

## Files

```
Makefile, docker-compose.yml    build and run
baseline_schema.json, improved_schema.json, config/stopwords_en.txt
queries/, qrels/, results/
scripts/query_solr.py           queries a core with every JSON file of a folder
scripts/solr2trec.py            Solr results to TREC run format (one row per film)
scripts/qrels2trec.py           qrels files to TREC format
scripts/plot_pr.py              precision-recall plots
scripts/pool_sheet.py           judging sheets for films not judged yet
scripts/compare.py              comparison table and chart of the setups
scripts/voting.py               ranking by votes (used by query_solr.py) and the grid of voting rules
scripts/agreement.py            agreement between blind LLM judgments and the group's
qrels_llm/                      LLM judgments with reasons, and the blind judgments of the agreement check
evaluate.sh                     one evaluation: queries, qrels, core, output folder
filmsSchema.json                schema of a films core, not used yet
```
