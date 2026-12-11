#!/usr/bin/env python3
"""Build a local IMDb ID -> TMDB poster path map for the film collection."""

import argparse
import json
import os
import sys
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent.parent
FILMS = ROOT / "data/documents/films.jsonl"
OUTPUT = Path(os.environ.get("POSTER_MAP", Path(__file__).resolve().parent / "posters.json"))


def find_poster(imdb_id, token):
    url = f"https://api.themoviedb.org/3/find/{quote(imdb_id)}?external_source=imdb_id"
    request = Request(url, headers={"Authorization": f"Bearer {token}", "accept": "application/json"})
    with urlopen(request, timeout=20) as response:
        result = json.loads(response.read())
    films = result.get("movie_results", [])
    return films[0].get("poster_path") if films else None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, help="Only look up the first N films (useful for a quick demo).")
    args = parser.parse_args()
    token = os.environ.get("TMDB_ACCESS_TOKEN")
    if not token:
        sys.exit("Set TMDB_ACCESS_TOKEN to your TMDB API Read Access Token, then run this script again.")
    if not FILMS.exists():
        sys.exit(f"Film collection not found at {FILMS}. Build the data pipeline first.")

    films = []
    seen = set()
    with FILMS.open(encoding="utf-8") as source:
        for line in source:
            row = json.loads(line)
            imdb_id = row.get("imdb_id")
            if imdb_id and imdb_id not in seen:
                seen.add(imdb_id)
                films.append(imdb_id)
    if args.limit:
        films = films[:args.limit]

    try:
        cache = json.loads(OUTPUT.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        cache = {}
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    pending = [film for film in films if film not in cache]
    print(f"Looking up {len(pending)} of {len(films)} films; {len(cache)} already cached.")
    for index, imdb_id in enumerate(pending, 1):
        try:
            cache[imdb_id] = find_poster(imdb_id, token)
        except HTTPError as exc:
            if exc.code == 401:
                sys.exit("TMDB rejected the access token. Check TMDB_ACCESS_TOKEN in your shell.")
            print(f"{imdb_id}: TMDB returned HTTP {exc.code}; skipping", file=sys.stderr)
        except (URLError, TimeoutError, json.JSONDecodeError) as exc:
            print(f"{imdb_id}: lookup failed ({exc}); skipping", file=sys.stderr)
        if index % 20 == 0 or index == len(pending):
            OUTPUT.write_text(json.dumps(cache, indent=2), encoding="utf-8")
            print(f"Processed {index}/{len(pending)} lookups")
        time.sleep(0.25)
    OUTPUT.write_text(json.dumps(cache, indent=2), encoding="utf-8")
    found = sum(bool(cache.get(film)) for film in films)
    print(f"Saved poster paths for {found}/{len(films)} films in {OUTPUT}")


if __name__ == "__main__":
    main()
