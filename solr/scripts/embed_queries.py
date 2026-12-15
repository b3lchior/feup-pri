#!/usr/bin/env python3
"""Turn keyword query files into kNN queries for the semantic cores.

Reads every Solr JSON request of ``--src``, encodes its query text with the
model used for the documents, and writes a request with the same file name to
``--out``. The fields, filters, grouping and number of rows are kept; the
keyword scoring parameters (defType, qf, pf, mm...) do not apply to vectors and
are dropped.

The same files work for both semantic cores. Solr groups the nearest vectors by
film, so each film is ranked by its best review, chunk or plot.
"""

import argparse
import json
from pathlib import Path


def semantic_request(request, vector, field, top_k):
    """Return the request with its keyword query replaced by a kNN query."""
    values = ", ".join(str(round(float(value), 6)) for value in vector)
    params = {
        name: value
        for name, value in request.get("params", {}).items()
        if name == "rows" or name.split(".")[0] == "group"
    }
    return {
        **request,
        "query": f"{{!knn f={field} topK={top_k}}}[{values}]",
        "params": params,
    }


def main():
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--src", type=Path, required=True, help="folder with the keyword queries")
    parser.add_argument("--out", type=Path, required=True, help="folder for the kNN queries")
    parser.add_argument(
        "--model",
        default="sentence-transformers/all-MiniLM-L6-v2",
        help="must be the model given to embed_docs.py",
    )
    parser.add_argument("--device", default=None, help="cpu, cuda or mps (default: automatic)")
    parser.add_argument("--field", default="vector", help="vector field of the semantic cores")
    parser.add_argument(
        "--top-k",
        type=int,
        default=1000,
        help="nearest vectors to retrieve before grouping by film; too few gives fewer films than rows",
    )
    args = parser.parse_args()

    if args.top_k <= 0:
        parser.error("--top-k must be positive")
    paths = sorted(args.src.glob("*.json"))
    if not paths:
        parser.error(f"No query files in {args.src}")

    try:
        from sentence_transformers import SentenceTransformer
    except ImportError:
        parser.error("Install sentence-transformers before running this script")

    requests = [json.loads(path.read_text(encoding="utf-8")) for path in paths]
    model = SentenceTransformer(args.model, device=args.device)
    vectors = model.encode([request["query"] for request in requests], normalize_embeddings=True)

    args.out.mkdir(parents=True, exist_ok=True)
    for path, request, vector in zip(paths, requests, vectors):
        semantic = semantic_request(request, vector, args.field, args.top_k)
        (args.out / path.name).write_text(json.dumps(semantic, indent=4) + "\n", encoding="utf-8")
        print(f"{path.name}: {request['query']}")


if __name__ == "__main__":
    main()
