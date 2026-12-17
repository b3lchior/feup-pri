#!/usr/bin/env python3
"""For each query, list the top films with the chunk that ranked them."""
import argparse
import glob
import json
from pathlib import Path

import requests

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--queries", type=Path, default=Path("queries/semantic"))
    parser.add_argument("--core", required=True)
    parser.add_argument("--uri", default="http://localhost:8983/solr")
    args = parser.parse_args()

    for query_file in sorted(glob.glob(args.queries.joinpath("*.json").as_posix())):
        request = json.load(open(query_file))
        sentence = request["params"].get("query_text", "")
        request["fields"] += ", chunk_text"
        docs = requests.post(f"{args.uri}/{args.core}/select", json=request).json()["response"]["docs"]
        later = sum(1 for d in docs if d.get("chunk_no", 0) > 0)
        print(f"\n=== {Path(query_file).stem}: {sentence}")
        print(f"{len(docs)} films; {later} ranked by a chunk after the first one")
        for rank, d in enumerate(docs, start=1):
            print(f"{rank:2}. {d.get('film_title')} ({d.get('film_year')}) {d['film_imdb_id']} "
                  f"[{d.get('source')}/{d.get('perspective')} chunk {d.get('chunk_no')}, score {d['score']:.3f}]")
            print(f"    {d.get('chunk_text', '')[:300]}")
