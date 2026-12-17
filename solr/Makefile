SHELL := /bin/bash

export HOST_UID := $(shell id -u)
export HOST_GID := $(shell id -g)

SOLR := http://localhost:8983/solr
CORE := reviews
SOURCE := ../data/documents/reviews.jsonl
INDEX := ../data/solr/home
IMPROVED_CORE := reviews_improved

EMB := ../data/semantic
SEMANTIC_CORES := semantic_whole semantic_chunks

.PHONY: all up schema populate improved improved-schema down clean trec_eval requirements pool pool-rerank evaluate rerank-timing \
	semantic-cores embed index-semantic semantic-queries evaluate-semantic pool-semantic \
	final-runs final-evaluate final-sheet final-apply evaluate-feedback m3-figures

all: up schema populate

up:
	mkdir -p $(INDEX)
	docker compose up -d
	timeout 120 bash -c 'until curl -sf $(SOLR)/$(CORE)/admin/ping > /dev/null; do sleep 2; done'

schema:
	@if curl -sf $(SOLR)/$(CORE)/schema/fields/film_imdb_id > /dev/null; then \
		echo "schema already loaded (run make clean to start over)"; \
	else \
		curl -s --fail-with-body -X POST -H 'Content-Type: application/json' --data-binary @baseline_schema.json $(SOLR)/$(CORE)/schema; \
	fi

populate: $(SOURCE)
	curl -s --fail-with-body -X POST -H 'Content-Type: application/json' -T $(SOURCE) '$(SOLR)/$(CORE)/update/json/docs?commit=true'

improved: improved-schema
	$(MAKE) populate CORE=$(IMPROVED_CORE)

improved-schema: up
	@if ! curl -sf $(SOLR)/$(IMPROVED_CORE)/admin/ping > /dev/null; then \
		docker compose exec -T solr solr create -c $(IMPROVED_CORE); \
	fi
	@if curl -sf $(SOLR)/$(IMPROVED_CORE)/schema/fieldtypes/review_text_en > /dev/null; then \
		echo "improved schema already loaded; use a new IMPROVED_CORE after changing the schema or stopwords"; \
	else \
		docker compose cp config/stopwords_en.txt solr:/var/solr/data/$(IMPROVED_CORE)/conf/stopwords_en.txt && \
		curl -s --fail-with-body -X POST -H 'Content-Type: application/json' --data-binary @improved_schema.json $(SOLR)/$(IMPROVED_CORE)/schema; \
	fi

down:
	docker compose down

clean:
	docker compose down
	rm -rf $(INDEX)

trec_eval:
	git clone https://github.com/usnistgov/trec_eval.git trec_eval
	$(MAKE) -C trec_eval

requirements:
	../.venv/bin/python -m pip install -r requirements.txt

pool:
	./scripts/pool_sheet.py --run queries/improved:$(IMPROVED_CORE) --run queries/baseline:$(IMPROVED_CORE) --judged queries/baseline:$(CORE)

pool-rerank:
	./scripts/pool_sheet.py --run queries/cross_encoder_100:$(IMPROVED_CORE) --judged queries/baseline:$(CORE) --judged queries/baseline:$(IMPROVED_CORE) --judged queries/improved:$(IMPROVED_CORE) --out ../data/judging/rerank_pool

evaluate:
	./evaluate.sh queries/baseline qrels $(CORE) results/baseline
	./evaluate.sh queries/baseline qrels $(IMPROVED_CORE) results/analysis_only
	./evaluate.sh queries/improved qrels $(IMPROVED_CORE) results/improved
	./evaluate.sh queries/bi_encoder qrels $(IMPROVED_CORE) results/bi_encoder
	./evaluate.sh queries/cross_encoder qrels $(IMPROVED_CORE) results/cross_encoder
	./evaluate.sh queries/cross_encoder_100 qrels $(IMPROVED_CORE) results/cross_encoder_100
	./scripts/compare.py results/baseline results/analysis_only results/improved results/bi_encoder results/cross_encoder results/cross_encoder_100

rerank-timing:
	./scripts/rerank.py

semantic-cores: up
	@for core in $(SEMANTIC_CORES); do \
		curl -sf $(SOLR)/$$core/admin/ping > /dev/null || docker compose exec -T solr solr create -c $$core; \
		curl -sf $(SOLR)/$$core/schema/fields/vector > /dev/null || \
			curl -s --fail-with-body -X POST -H 'Content-Type: application/json' --data-binary @semantic_schema.json $(SOLR)/$$core/schema; \
	done

embed:
	./scripts/embed_docs.py --mode whole --out $(EMB)/whole
	./scripts/embed_docs.py --mode chunks --out $(EMB)/chunks

index-semantic: semantic-cores
	./scripts/index_semantic.py --emb $(EMB)/whole --core semantic_whole
	./scripts/index_semantic.py --emb $(EMB)/chunks --core semantic_chunks

semantic-queries:
	./scripts/embed_queries.py --src queries/improved --out queries/semantic

evaluate-semantic: semantic-queries
	./evaluate.sh queries/semantic qrels semantic_whole results/semantic_whole
	./evaluate.sh queries/semantic qrels semantic_chunks results/semantic_chunks
	./scripts/compare.py results/improved results/semantic_whole results/semantic_chunks --out results/semantic

pool-semantic: semantic-queries
	./scripts/pool_sheet.py --run queries/improved:$(IMPROVED_CORE) \
		--run queries/semantic:semantic_whole --run queries/semantic:semantic_chunks \
		--judged queries/baseline:$(CORE) --judged queries/baseline:$(IMPROVED_CORE) --judged queries/improved:$(IMPROVED_CORE)

# M3 final comparison and ablation (scripts/final_eval.py). final-runs needs Solr, the embeddings in $(EMB) and the
# re-ranking packages; the other targets work offline from the saved runs.
final-runs:
	./scripts/final_runs.py --emb $(EMB)

final-evaluate:
	./scripts/final_eval.py

final-sheet:
	./scripts/judging_sheet.py

final-apply:
	./scripts/apply_judgments.py

# Offline: draws the M3 figures of the report into ../documents/m3/latex/figs/ from the saved runs
m3-figures:
	./scripts/plot_m3_figures.py

# Relevance feedback (feedback/app.py) over the improved M2 setup, each member held out in turn, scored on the
# shared labels in qrels/. Needs Solr with the improved core. Member names are paired with their file names.
FEEDBACK_OUT := results/feedback
FEEDBACK_MEMBERS := Catarina:catarina Sara:sara João:joao Tiago:tiago

evaluate-feedback:
	mkdir -p $(FEEDBACK_OUT)
	set -e; for pair in $(FEEDBACK_MEMBERS); do \
		./scripts/evaluate_feedback.py --pooled-qrels --qrels qrels --judged judged --held-out "$${pair%%:*}" \
			--solr-url $(SOLR) --core $(IMPROVED_CORE) --output $(FEEDBACK_OUT)/$${pair##*:}.json; \
	done
	./scripts/feedback_summary.py $(FEEDBACK_OUT)

include m3.mk
