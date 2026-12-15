#!/usr/bin/env python3
"""Encode review and film plot text into resumable vector shards.

Whole mode writes one vector per review or film plot. Chunk mode splits long
text into overlapping word windows, keeping at most ``--max-chunks`` windows
per source document. Each shard consists of matching .npy vectors and .jsonl
metadata files; completed shards are skipped on subsequent runs.
"""

import argparse
import json
from itertools import islice
from pathlib import Path

import numpy as np

FILM_FIELDS = (
    "film_imdb_id",
    "film_title",
    "film_year",
    "film_imdb_rating",
    "film_tomatometer",
    "film_audience_score",
)


def chunk_words(text, size, stride, max_chunks):
    words = text.split()
    chunks = []
    for start in range(0, len(words), stride):
        chunks.append(" ".join(words[start : start + size]))
        if start + size >= len(words) or len(chunks) == max_chunks:
            break
    return chunks


def review_text(document):
    text = document.get("text") or ""
    if document.get("perspective") == "audience" and document.get("summary"):
        return f"{document['summary']}. {text}".strip()
    return text.strip()


def source_documents(reviews_path, films_path, review_limit):
    """Yield metadata and text for each review and available film plot."""
    with reviews_path.open(encoding="utf-8") as lines:
        for line in islice(lines, review_limit):
            document = json.loads(line)
            metadata = {
                "parent_id": document["id"],
                "source": "review",
                "perspective": document.get("perspective"),
                "text_kind": document.get("text_kind"),
                "language": document.get("language"),
            }
            metadata.update({field: document.get(field) for field in FILM_FIELDS})
            yield metadata, review_text(document)

    with films_path.open(encoding="utf-8") as lines:
        for line in lines:
            film = json.loads(line)
            plot = (film.get("plot_summary") or "").strip()
            if not plot:
                continue
            metadata = {
                "parent_id": f"plot_{film['imdb_id']}",
                "source": "plot",
                "perspective": "film",
                "text_kind": "plot",
                "language": "en",
                "film_imdb_id": film["imdb_id"],
                "film_title": film.get("title"),
                "film_year": film.get("year"),
                "film_imdb_rating": film.get("imdb_rating"),
                "film_tomatometer": film.get("tomatometer"),
                "film_audience_score": film.get("audience_score"),
            }
            yield metadata, plot


def embedding_items(args):
    """Yield a metadata record for every vector to be written."""
    for metadata, text in source_documents(args.reviews, args.films, args.limit):
        if not text:
            continue
        pieces = (
            [text]
            if args.mode == "whole"
            else chunk_words(text, args.size, args.stride, args.max_chunks)
        )
        for number, piece in enumerate(pieces):
            yield {
                **metadata,
                "id": f"{metadata['parent_id']}#{number}",
                "chunk_no": number,
                "chunk_text": piece,
            }


def main():
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--mode", choices=("whole", "chunks"), required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument(
        "--reviews", type=Path, default=Path("../data/documents/reviews.jsonl")
    )
    parser.add_argument(
        "--films", type=Path, default=Path("../data/documents/films.jsonl")
    )
    parser.add_argument("--model", default="sentence-transformers/all-MiniLM-L6-v2")
    parser.add_argument("--device", default=None, help="cpu, cuda or mps (default: automatic)")
    parser.add_argument("--size", type=int, default=150, help="words per chunk")
    parser.add_argument("--stride", type=int, default=100, help="words between chunk starts")
    parser.add_argument("--max-chunks", type=int, default=20, help="maximum chunks per document")
    parser.add_argument("--shard", type=int, default=20_000, help="vectors per shard")
    parser.add_argument("--batch", type=int, default=64, help="model batch size")
    parser.add_argument("--limit", type=int, default=None, help="limit reviews for a trial run")
    args = parser.parse_args()

    if args.size <= 0 or args.stride <= 0 or args.max_chunks <= 0:
        parser.error("--size, --stride, and --max-chunks must be positive")
    if args.shard <= 0 or args.batch <= 0:
        parser.error("--shard and --batch must be positive")
    if args.limit is not None and args.limit < 0:
        parser.error("--limit cannot be negative")

    try:
        from sentence_transformers import SentenceTransformer
    except ImportError:
        parser.error("Install sentence-transformers before running this script")

    model = SentenceTransformer(args.model, device=args.device)
    args.out.mkdir(parents=True, exist_ok=True)

    stream = iter(embedding_items(args))
    shard_number = 0
    total_vectors = 0
    while batch := list(islice(stream, args.shard)):
        vectors_path = args.out / f"shard_{shard_number:05d}.npy"
        metadata_path = args.out / f"shard_{shard_number:05d}.jsonl"
        if not (vectors_path.exists() and metadata_path.exists()):
            vectors = model.encode(
                [item["chunk_text"] for item in batch],
                batch_size=args.batch,
                normalize_embeddings=True,
                show_progress_bar=True,
            )
            np.save(vectors_path, np.asarray(vectors, dtype=np.float32))
            with metadata_path.open("w", encoding="utf-8") as output:
                output.writelines(
                    json.dumps(item, ensure_ascii=False) + "\n" for item in batch
                )
        total_vectors += len(batch)
        print(f"shard {shard_number}: {total_vectors:,} vectors so far", flush=True)
        shard_number += 1


if __name__ == "__main__":
    main()
