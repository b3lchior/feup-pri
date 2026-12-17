# M3, included by the Makefile. The setups run on reviews_signals, the improved core plus the
# fields film_score_gap and review_sentiment (pipeline/data_signals.py).
# make evaluate-m3 QRELS=<folder> JUDGED=<folder> M3_OUT=<folder> evaluates with other judgements.
SIGNALS_CORE := reviews_signals
SIGNALS_SOURCE := ../data/documents/reviews_signals.jsonl
QRELS := qrels
JUDGED := judged
M3_OUT := results

# Requests written by scripts/make_signal_queries.py. A signal applies to the needs that ask for
# it, or to every need in the _all setups. collapse is the improved setup of M2 with {!collapse}
# instead of grouping, because Solr ignores rq={!rerank} with grouping.
GAP_SETUPS := gap_boost gap_bf gap_bq gap_frange gap_rerank \
	gap_boost_all gap_bf_all gap_bq_all gap_frange_all gap_rerank_all
QUALITY_SETUPS := quality_kind quality_critic quality_length quality_all quality_bq quality_frange
RATING_SETUPS := rating rating_all sentiment sentiment_all
M3_SETUPS := collapse $(GAP_SETUPS) $(QUALITY_SETUPS) $(RATING_SETUPS)

# Filters that make no sense for the other needs are evaluated, but their films are not judged
POOL_SETUPS := $(filter-out gap_frange_all,$(M3_SETUPS))

.PHONY: signals-core signals runs-m3 evaluate-m3 pool-m3

signals-core:
	$(MAKE) improved-schema IMPROVED_CORE=$(SIGNALS_CORE)
	@if curl -sf $(SOLR)/$(SIGNALS_CORE)/schema/fields/film_score_gap > /dev/null; then \
		echo "signals core already built: use a new SIGNALS_CORE to index again"; \
	else \
		curl -s --fail-with-body -X POST -H 'Content-Type: application/json' --data-binary @signals_schema.json $(SOLR)/$(SIGNALS_CORE)/schema && \
		$(MAKE) populate CORE=$(SIGNALS_CORE) SOURCE=$(SIGNALS_SOURCE); \
	fi

signals:
	./scripts/make_signal_queries.py

runs-m3: signals
	set -e -o pipefail; for setup in $(M3_SETUPS); do \
		mkdir -p $(M3_OUT)/$$setup; \
		./scripts/query_solr.py --queries queries/$$setup --collection $(SIGNALS_CORE) \
			| ./scripts/solr2trec.py > $(M3_OUT)/$$setup/run.trec; \
	done

evaluate-m3: runs-m3
	./scripts/qrels2trec.py --qrels $(QRELS) > $(M3_OUT)/qrels.trec
	set -e; for setup in $(M3_SETUPS); do \
		./trec_eval/trec_eval -q -m all_trec $(M3_OUT)/qrels.trec $(M3_OUT)/$$setup/run.trec > $(M3_OUT)/$$setup/trec_eval.txt; \
	done
	./scripts/summarize.py $(addprefix $(M3_OUT)/,$(M3_SETUPS)) --judged $(JUDGED) > $(M3_OUT)/m3_summary.md

pool-m3: signals
	./scripts/pool_sheet.py --run queries/improved:$(IMPROVED_CORE) \
		$(foreach setup,$(POOL_SETUPS),--run queries/$(setup):$(SIGNALS_CORE)) \
		--judged queries/baseline:$(CORE) --judged queries/baseline:$(IMPROVED_CORE) --judged queries/improved:$(IMPROVED_CORE) \
		--out ../data/judging/pool_m3_signals
