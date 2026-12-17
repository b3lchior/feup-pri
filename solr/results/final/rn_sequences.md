# R/N sequences of the top 10 films

R relevant, N not relevant, ? not judged yet (counted as not relevant by trec_eval).

## Q1: audiences liked the film although critics disliked it

| Setup | Top 10 | P@10 |
|---|---|---|
| Baseline (M2) | `NNRNNNNRNN` | 0.2 |
| Improved (M2) | `NNRRRNRNRN` | 0.5 |
| Cross-encoder re-ranking | `NRNRRRNNRN` | 0.5 |
| Semantic, review chunks | `RNNNRRRNRR` | 0.6 |
| Fusion: improved x2 + semantic chunks | `NRNNNNNRRN` | 0.3 |
| Final: fusion + gap filter on Q1 | `RRRNRRRRRR` | 0.9 |

## Q2: films about coping with grief and the loss of a loved one

| Setup | Top 10 | P@10 |
|---|---|---|
| Baseline (M2) | `NRRRRNNRNR` | 0.6 |
| Improved (M2) | `RNRRNRRRNR` | 0.7 |
| Cross-encoder re-ranking | `RRRNRNNRNN` | 0.5 |
| Semantic, review chunks | `RNRNNRNRNR` | 0.5 |
| Fusion: improved x2 + semantic chunks | `RRRRNNNRRN` | 0.6 |
| Final: fusion + gap filter on Q1 | `RRRRNNNRRN` | 0.6 |

## Q3: great acting but slow pacing

| Setup | Top 10 | P@10 |
|---|---|---|
| Baseline (M2) | `NNRRRRRNRN` | 0.6 |
| Improved (M2) | `RRRNRRNRRR` | 0.8 |
| Cross-encoder re-ranking | `RRNRNNRRRR` | 0.7 |
| Semantic, review chunks | `RNNNRNNNRN` | 0.3 |
| Fusion: improved x2 + semantic chunks | `NRNRRRNRRR` | 0.7 |
| Final: fusion + gap filter on Q1 | `NRNRRRNRRR` | 0.7 |

## Q4: films where the audience found the story confusing

| Setup | Top 10 | P@10 |
|---|---|---|
| Baseline (M2) | `NRNRRRNRNN` | 0.5 |
| Improved (M2) | `NRNNRNNRNN` | 0.3 |
| Cross-encoder re-ranking | `NRRRNRRNRN` | 0.6 |
| Semantic, review chunks | `RRNRNRRNNN` | 0.5 |
| Fusion: improved x2 + semantic chunks | `RRRNRNRRNR` | 0.7 |
| Final: fusion + gap filter on Q1 | `RRRNRNRRNR` | 0.7 |

## Q5: film set in an isolated and hostile environment

| Setup | Top 10 | P@10 |
|---|---|---|
| Baseline (M2) | `RRRRNRNRNN` | 0.6 |
| Improved (M2) | `RRRNNNNNNR` | 0.4 |
| Cross-encoder re-ranking | `RRNRNRNNRR` | 0.6 |
| Semantic, review chunks | `NNNNNRNNRN` | 0.2 |
| Fusion: improved x2 + semantic chunks | `RRNRNRRRNN` | 0.6 |
| Final: fusion + gap filter on Q1 | `RRNRNRRRNN` | 0.6 |
