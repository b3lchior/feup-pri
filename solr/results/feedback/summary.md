# Relevance feedback evaluation

Labels: pooled M2 qrels (exploratory). Each member is held out in turn. M2 is the improved setup without feedback; Personal adds the held-out member's votes as on the site (boosts for terms of the liked films, a penalty for reviews with terms of the disliked films), and the two runs after it keep only one of those parts; Shared boosts the films the other three members agree on (at least 3 votes, 70% likes) and down-ranks the ones they agree to dislike. The held-out member's voted films are removed from every run and from the relevant films. AP is computed on the top 30, as trec_eval -M 30.

## AP / P@10 / R@30 per held-out member

| Member | M2 | Personal | Liked terms only | Disliked terms only | Shared |
|---|---|---|---|---|---|
| Catarina | 0.190 / 0.580 / 0.315 | 0.124 / 0.420 / 0.214 | 0.188 / 0.580 / 0.311 | 0.126 / 0.420 / 0.214 | 0.201 / 0.580 / 0.315 |
| João | 0.179 / 0.500 / 0.306 | 0.135 / 0.420 / 0.242 | 0.176 / 0.500 / 0.300 | 0.135 / 0.440 / 0.236 | 0.172 / 0.480 / 0.270 |
| Sara | 0.173 / 0.520 / 0.317 | 0.071 / 0.280 / 0.183 | 0.167 / 0.540 / 0.307 | 0.071 / 0.280 / 0.177 | 0.181 / 0.540 / 0.312 |
| Tiago | 0.184 / 0.540 / 0.312 | 0.112 / 0.380 / 0.222 | 0.179 / 0.540 / 0.304 | 0.111 / 0.400 / 0.212 | 0.195 / 0.560 / 0.312 |
| **Mean** | **0.181 / 0.535 / 0.313** | **0.110 / 0.375 / 0.215** | **0.177 / 0.540 / 0.306** | **0.111 / 0.385 / 0.210** | **0.187 / 0.540 / 0.302** |

## AP / P@10 per information need, mean over the four members

| Need | M2 | Personal | Liked terms only | Disliked terms only | Shared |
|---|---|---|---|---|---|
| Q1 | 0.078 / 0.47 | 0.038 / 0.33 | 0.077 / 0.47 | 0.041 / 0.33 | 0.078 / 0.47 |
| Q2 | 0.251 / 0.62 | 0.172 / 0.53 | 0.242 / 0.62 | 0.173 / 0.53 | 0.251 / 0.62 |
| Q3 | 0.287 / 0.75 | 0.089 / 0.35 | 0.285 / 0.78 | 0.089 / 0.35 | 0.287 / 0.75 |
| Q4 | 0.126 / 0.35 | 0.041 / 0.17 | 0.120 / 0.35 | 0.040 / 0.17 | 0.107 / 0.30 |
| Q5 | 0.164 / 0.47 | 0.212 / 0.50 | 0.163 / 0.47 | 0.211 / 0.55 | 0.213 / 0.55 |

## Feedback used and films nobody judged

Likes and dislikes are the held-out member's votes over the five needs. Films nobody judged count as not relevant; the counts are summed over the five needs, in the top 10 / top 30.

| Member | Likes | Dislikes | M2 | Personal | Liked terms only | Disliked terms only | Shared |
|---|---|---|---|---|---|---|---|
| Catarina | 13 | 8 | 0 / 0 | 8 / 41 | 0 / 0 | 8 / 41 | 0 / 6 |
| João | 13 | 8 | 0 / 0 | 5 / 38 | 0 / 0 | 5 / 38 | 4 / 19 |
| Sara | 19 | 12 | 0 / 0 | 12 / 58 | 0 / 0 | 12 / 60 | 0 / 7 |
| Tiago | 16 | 10 | 0 / 0 | 8 / 42 | 0 / 0 | 8 / 45 | 0 / 6 |
