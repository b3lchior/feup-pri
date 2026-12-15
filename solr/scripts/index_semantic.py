#!/usr/bin/env python3
"""Post embedding shards created by embed_docs.py to a Solr core."""

import argparse
import json
from pathlib import Path

import numpy as np
import requests


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--emb", type=Path, required=True, help="Folder written by embed_docs.py")
    parser.add_argument("--core", required=True, help="Solr core to update")
    parser.add_argument("--uri", default="http://localhost:8983/solr")
    parser.add_argument("--batch", type=int, default=500, help="Documents per Solr update request")
    args = parser.parse_args()
    if args.batch <= 0:
        parser.error("--batch must be a positive integer")
    if not args.emb.is_dir():
        parser.error(f"Embedding directory does not exist: {args.emb}")

    vector_files = sorted(args.emb.glob("shard_*.npy"))
    if not vector_files:
        parser.error(f"No shard_*.npy files found in {args.emb}")

    update_url = f"{args.uri.rstrip('/')}/{args.core}/update"
    total = 0
    with requests.Session() as session:
        for vectors_path in vector_files:
            metadata_path = vectors_path.with_suffix(".jsonl")
            if not metadata_path.is_file():
                parser.error(f"Missing metadata shard: {metadata_path}")
            vectors = np.load(vectors_path, mmap_mode="r")
            with metadata_path.open(encoding="utf-8") as metadata_file:
                metadata = [json.loads(line) for line in metadata_file]
            if len(metadata) != len(vectors):
                parser.error(f"{vectors_path}: metadata and vector counts differ")

            for start in range(0, len(metadata), args.batch):
                end = start + args.batch
                documents = []
                for item, vector in zip(metadata[start:end], vectors[start:end]):
                    document = {key: value for key, value in item.items() if value is not None}
                    document["vector"] = [round(float(value), 6) for value in vector]
                    documents.append(document)
                response = session.post(update_url, json=documents, timeout=120)
                response.raise_for_status()
                total += len(documents)
            print(f"{vectors_path.name}: {total:,} documents posted", flush=True)

        response = session.get(update_url, params={"commit": "true"}, timeout=120)
        response.raise_for_status()
    print("committed")


if __name__ == "__main__":
    main()
