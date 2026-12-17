# Solr retrieval (Milestones 2 and 3)

Retrieval setups over the same 438,629 reviews, run in one Solr 10 container:

| Setup | Core | Schema | Queries |
|---|---|---|---|
| baseline | `reviews` | `baseline_schema.json` (tokenizer, accent folding, lowercase) | `queries/baseline/` |
| analysis only | `reviews_improved` | `improved_schema.json` (adds possessive removal, stopwords, Porter stemming) | `queries/baseline/` |
| improved | `reviews_improved` | `improved_schema.json` | `queries/improved/` (adds field boosts, phrase boosts, minimum match, English-only filter) |
| bi-encoder | `reviews_improved` | `improved_schema.json` | `queries/bi_encoder/` (the improved top 30 films, re-ordered by `all-MiniLM-L6-v2` embeddings) |
| cross-encoder | `reviews_improved` | `improved_schema.json` | `queries/cross_encoder/` (the improved top 30 films, re-ordered by `ms-marco-MiniLM-L-6-v2`) |
| cross-encoder, 100 films | `reviews_improved` | `improved_schema.json` | `queries/cross_encoder_100/` (the improved top 100 films, re-ordered the same way, top 30 kept) |
| semantic, whole reviews | `semantic_whole` | `semantic_schema.json` (one `all-MiniLM-L6-v2` vector per review or plot, HNSW) | `queries/semantic/` (kNN with the improved sentence and filters) |
| semantic, review chunks | `semantic_chunks` | `semantic_schema.json` (one vector per 150-word window, every 100 words) | `queries/semantic/` |
| final system | `reviews_improved` + `semantic_chunks` | | improved and semantic chunks fused by reciprocal rank fusion (see [Final system](#final-system-m3)) |

## Requirements

Docker, `make`, `git`, `gcc`, and the Python environment of the repository (`../.venv`, with `requests`, `matplotlib`, `numpy`). Activate it before running any script: `source ../.venv/bin/activate`.

The re-ranking setups also need PyTorch (CPU build) and `sentence-transformers`, listed in `requirements.txt` and installed into `../.venv` by `make requirements` (about 1.3 GB). The first run downloads both models from Hugging Face (about 180 MB) into `~/.cache/huggingface`.

## Build

```sh
make              # starts Solr, loads baseline_schema.json, indexes ../data/documents/reviews.jsonl into core reviews
make improved     # creates core reviews_improved, loads improved_schema.json and the stopwords, indexes the same file
make trec_eval    # once: downloads and compiles trec_eval into trec_eval/
make requirements # once: installs the re-ranking packages into ../.venv
```

Each index build takes about 2 minutes and about 1 GB under `../data/solr/home`. After changing a schema or the stopword list, rebuild from scratch with `make clean && make && make improved`. Never run `make populate` on an existing index: replaced documents stay in the index until segments merge and distort the scores.

### Semantic cores

The semantic setups, the final system and the site need the review embeddings in `../data/semantic/{whole,chunks}` (`shard_*.npy` vectors with `shard_*.jsonl` metadata):

```sh
make embed           # encodes every review and plot with all-MiniLM-L6-v2: hours on a CPU (it resumes where it stopped)
tar -xf ../data/semantic.tar -C ../data   # or unpack the shared copy instead (about 4.9 GB)
make index-semantic  # creates semantic_whole and semantic_chunks, loads semantic_schema.json and posts the vectors
```

There are 440,122 whole-review vectors and 1,277,467 chunk vectors (1,730 of them from plot summaries). Each review is cut into windows of 150 words, one every 100 words, at most 20 per review. The vectors are normalised and compared by cosine similarity; Solr's kNN query searches an HNSW graph, so its results are approximate.

Indexing the chunks takes about 17 minutes and 5 GB of disk. Solr reads the vectors outside its Java heap, through the operating system's file cache, so on a machine with 8 GB of RAM set `SOLR_HEAP` in `docker-compose.yml` to 2g.

## Queries

Every file in `queries/<setup>/` is a Solr JSON request. The file name is the query id (`0001.json` is query 1) and must match `qrels/0001.txt`. To run one:

```sh
curl -s -X POST -H 'Content-Type: application/json' -d @queries/baseline/0001.json http://localhost:8983/solr/reviews/select
```

Results are grouped by film (`group.field=film_imdb_id`), so each row is one film ranked by its best-matching review.

## Re-ranking

A request with a `rerank` block (`queries/bi_encoder/`, `queries/cross_encoder/`, `queries/cross_encoder_100/`) is not sent to Solr as it is: `scripts/rerank.py` re-orders its results instead. The rest of the request is the improved one, unchanged.

```json
"rerank": {"encoder": "cross", "model": "cross-encoder/ms-marco-MiniLM-L-6-v2", "candidates": 30, "reviews": 3}
```

1. Solr runs the request with `rows` = `candidates` films and keeps each film's `reviews` best reviews (`group.limit=3`, grouped format). These are the same films, in the same order, as the improved setup.
2. Each review becomes one text: the audience headline (`summary`) or the critic quote (`quote`), when it is not already part of the review, followed by `text`.
3. `"encoder": "cross"` scores every query–review pair with a cross-encoder, which reads the query and the review together (at most 512 tokens per pair; longer reviews are cut). `"encoder": "bi"` embeds the query and each review separately and scores them by cosine similarity (at most 256 tokens per review), as a stored whole-review embedding would.
4. A film's score is its best review's score. The films are sorted by it and the first `rows` (30) are returned, in the same shape as a grouped Solr answer: one row per film, the film's best review with its fields, and the film's score.

This runs in Python, outside Solr, because Solr's `{!rerank}` and `{!ltr}` query parsers cannot run a cross-encoder. The models run on the CPU, 8 pairs at a time (32 at a time needed about 1.1 GB of memory and was slower).

## Judging

`qrels/NNNN.txt` lists, one per line, the `film_imdb_id` of every film judged relevant for query NNNN. Unlisted films count as not relevant, so every film in the top 30 of every setup must be judged.

```sh
make pool     # writes ../data/judging/pool/NNNN.md with the films not judged yet
```

Read a sheet, then add the `film_imdb_id` of every film you judge relevant to `qrels/NNNN.txt`, one per line, with no blank lines. `trec_eval` fails on duplicates, so afterwards run `sort -u qrels/NNNN.txt -o qrels/NNNN.txt`.

The sheets are written to `../data/`, which is git-ignored, because they contain review text.

Re-ordering the same 30 films needs no new judgments. The 100-film run brings films from ranks 31–100 into its top 30:

```sh
make pool-rerank  # writes ../data/judging/rerank_pool/NNNN.md with those films not judged yet
```

## Evaluate

```sh
make evaluate
```

Runs the six configurations, saves `trec_eval.txt` and the precision-recall plots of each in `results/<setup>/`, prints one table per metric (AP, P@10, R@30, per query and mean), and writes `results/comparison.png`. Run it only after the pool is judged.

```sh
make rerank-timing
```

Times each re-ranking setup on every query (median of 5 runs, after one warm-up run that loads the model) and writes `results/rerank_timing.tsv`: the number of films and reviews scored, the time of the improved request, of the first stage (the same request with 3 reviews per film and their texts), of the model, and the time added (first stage + model − improved request).

## Final system (M3)

The final system fuses the improved request (weight 2) with semantic search over review chunks (weight 1) by reciprocal rank fusion, and for Q1 keeps only films whose audience score is at least 25 points above the Tomatometer. Every setup, including the document signals and the semantic runs, is scored on the same labels (`qrels/`).

```sh
make final-runs      # needs Solr, the semantic embeddings (EMB=...) and the models: writes every run
make final-sheet     # writes ../data/judging/m3_final.md: labels to confirm and films not judged yet
make final-apply     # reads the ticked sheet into qrels/ and judged/, and records it in judgements_m3_final.csv
make final-evaluate  # offline: scores every setup, writes results/final/ and refreshes the older results
make m3-figures      # offline: draws the M3 figures of the report into ../documents/m3/latex/figs/
```

`results/final/` holds `summary.md` (main comparison, ablation, variants, fusion weight sweep, per-query AP), `rn_sequences.md` (relevant or not, top 10 of every query), `precision_recall.png` and `discussion.md`.

The relevance feedback of the site (`../feedback/`) is evaluated apart, on the improved core, with each member held out in turn and the shared labels:

```sh
make evaluate-feedback  # needs Solr with reviews_improved: writes results/feedback/<member>.json and summary.md
```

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
scripts/compare.py              comparison tables and chart of the setups
scripts/rerank.py               re-ranking with a cross-encoder or a bi-encoder (used by query_solr.py and pool_sheet.py) and its timing
scripts/final_runs.py           runs of every setup, and the 200-film lists that the final system fuses
scripts/final_eval.py           final system, ablation and variants: scores, tables, R/N sequences, plots
scripts/judging_sheet.py        judging sheet for the final comparison
scripts/apply_judgments.py      reads the ticked sheet into qrels/ and judged/
requirements.txt                Python packages of the re-ranking setups
evaluate.sh                     one evaluation: queries, qrels, core, output folder
filmsSchema.json                schema of a films core, not used yet
```
