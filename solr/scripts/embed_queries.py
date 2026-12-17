#!/usr/bin/env python3
"""Turn the lexical query files into knn query files, with the same sentence and filters.

The vector is written into each file, so query_solr.py, evaluate.sh and pool_sheet.py
work on the semantic cores without changes.
"""
import argparse
import glob
import json
from pathlib import Path

FIELDS = ("id, film_imdb_id, film_title, film_year, film_tomatometer, film_audience_score, "
          "film_imdb_rating, perspective, source, chunk_no, score")

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--src", type=Path, default=Path("queries/improved"))
    parser.add_argument("--out", type=Path, default=Path("queries/semantic"))
    parser.add_argument("--model", default="sentence-transformers/all-MiniLM-L6-v2")
    parser.add_argument("--topk", type=int, default=1000, help="nearest vectors before grouping by film")
    args = parser.parse_args()

    from sentence_transformers import SentenceTransformer
    model = SentenceTransformer(args.model)
    args.out.mkdir(parents=True, exist_ok=True)

    for query_file in sorted(glob.glob(args.src.joinpath("*.json").as_posix())):
        lexical = json.load(open(query_file))
        vector = model.encode(lexical["query"], normalize_embeddings=True).tolist()
        request = {
            "query": f"{{!knn f=vector topK={args.topk}}}[" + ",".join(f"{x:.6f}" for x in vector) + "]",
            "fields": FIELDS,
            "filter": lexical.get("filter", []),
            # query_text is ignored by Solr; it keeps the sentence readable in the file
            "params": {"group": "true", "group.field": "film_imdb_id", "group.main": "true", "rows": "30",
                       "query_text": lexical["query"]},
        }
        Path(args.out, Path(query_file).name).write_text(json.dumps(request, indent=2))
        print(f"{Path(query_file).stem}: {lexical['query']}")
