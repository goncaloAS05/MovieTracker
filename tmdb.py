"""
Thin wrapper around the TMDB API (v3).
Docs: https://developer.themoviedb.org/reference/intro/getting-started
"""
import os
import httpx
from dotenv import load_dotenv

load_dotenv()

TMDB_API_KEY = os.getenv("TMDB_API_KEY")
BASE_URL = "https://api.themoviedb.org/3"
IMAGE_BASE = "https://image.tmdb.org/t/p/w342"

GENRE_CACHE = {}  # populated on first use, maps genre_id -> name


def _get(path: str, params: dict = None):
    params = params or {}
    params["api_key"] = TMDB_API_KEY
    resp = httpx.get(f"{BASE_URL}{path}", params=params, timeout=10)
    resp.raise_for_status()
    return resp.json()


def _load_genres():
    """TMDB genres for movies and TV are separate lists with overlapping IDs.
    We merge them into one cache; good enough for a small hobby app."""
    if GENRE_CACHE:
        return
    for media_type in ("movie", "tv"):
        data = _get(f"/genre/{media_type}/list")
        for g in data.get("genres", []):
            GENRE_CACHE[g["id"]] = g["name"]


def _simplify(item: dict, default_type: str) -> dict | None:
    """Turn a TMDB list item (search/trending) into the dict the templates use.
    Returns None for things that aren't movies or series (e.g. people)."""
    item_type = item.get("media_type", default_type)
    if item_type not in ("movie", "tv"):
        return None
    genre_ids = item.get("genre_ids", [])
    genre_names = ", ".join(GENRE_CACHE[g] for g in genre_ids if g in GENRE_CACHE)
    return {
        "tmdb_id": item["id"],
        "name": item.get("title") or item.get("name"),
        "type": "movie" if item_type == "movie" else "series",
        "genre": genre_names or None,
        "release_year": _extract_year(item.get("release_date") or item.get("first_air_date")),
        "poster_url": f"{IMAGE_BASE}{item['poster_path']}" if item.get("poster_path") else None,
        "vote_average": item.get("vote_average"),
    }


def search(query: str, media_type: str = "multi") -> list[dict]:
    """Search TMDB for movies/series matching a query string.
    Returns a simplified list of dicts ready to display or insert."""
    _load_genres()
    data = _get(f"/search/{media_type}", {"query": query})
    return [r for r in (_simplify(i, media_type) for i in data.get("results", [])) if r]


TMDB_PAGE_SIZE = 20  # fixed by TMDB


def trending(offset: int = 0, limit: int = 30) -> tuple[list[dict], bool]:
    """Movies and series trending on TMDB this week, `limit` at a time.
    TMDB pages hold 20 items, so this fetches the page(s) covering
    [offset, offset + limit). Returns (items, whether more are available)."""
    _load_genres()
    first_page = offset // TMDB_PAGE_SIZE + 1
    last_page = (offset + limit - 1) // TMDB_PAGE_SIZE + 1
    items, total_pages = [], first_page
    for page in range(first_page, last_page + 1):
        data = _get("/trending/all/week", {"page": page})
        items.extend(data.get("results", []))
        total_pages = data.get("total_pages", page)
        if page >= total_pages:
            break
    start = offset - (first_page - 1) * TMDB_PAGE_SIZE
    window = items[start:start + limit]
    has_more = offset + limit < total_pages * TMDB_PAGE_SIZE
    results = []
    for i, item in enumerate(window):
        r = _simplify(item, "movie")
        if r:
            r["position"] = offset + i  # place in TMDB's trending list, for paging
            results.append(r)
    return results, has_more


def get_details(tmdb_id: int, media_type: str) -> dict:
    """Fetch runtime, season count, and per-season episode counts for a
    specific title (not included in search results)."""
    path = f"/movie/{tmdb_id}" if media_type == "movie" else f"/tv/{tmdb_id}"
    data = _get(path)
    if media_type == "movie":
        runtime = data.get("runtime")
        season_episode_counts = {}
    else:
        episode_runtimes = data.get("runtime", [])
        runtime = episode_runtimes[0] if episode_runtimes else None
        season_episode_counts = {
            str(s["season_number"]): s["episode_count"]
            for s in data.get("seasons", [])
            if s.get("season_number", 0) >= 1  # skip "Specials" (season 0)
        }
    return {
        "runtime": runtime,
        "total_seasons": len(season_episode_counts) or None,
        "season_episode_counts": season_episode_counts,
    }


PROFILE_BASE = "https://image.tmdb.org/t/p/w185"


def get_full_details(tmdb_id: int, media_type: str) -> dict:
    """Everything the details page needs: synopsis, genres, TMDB rating,
    runtime/seasons and the main cast, in a single API call."""
    path = f"/movie/{tmdb_id}" if media_type == "movie" else f"/tv/{tmdb_id}"
    data = _get(path, {"append_to_response": "credits"})

    if media_type == "movie":
        runtime = data.get("runtime")
        date = data.get("release_date")
    else:
        episode_runtimes = data.get("episode_run_time") or []
        runtime = episode_runtimes[0] if episode_runtimes else None
        date = data.get("first_air_date")

    cast = [
        {
            "name": c.get("name"),
            "character": c.get("character"),
            "profile_url": f"{PROFILE_BASE}{c['profile_path']}" if c.get("profile_path") else None,
        }
        for c in (data.get("credits") or {}).get("cast", [])[:12]
    ]

    return {
        "tmdb_id": tmdb_id,
        "name": data.get("title") or data.get("name"),
        "type": "movie" if media_type == "movie" else "series",
        "overview": data.get("overview"),
        "tagline": data.get("tagline"),
        "genres": [g["name"] for g in data.get("genres", [])],
        "vote_average": data.get("vote_average"),
        "vote_count": data.get("vote_count"),
        "release_year": _extract_year(date),
        "runtime": runtime,
        "number_of_seasons": data.get("number_of_seasons"),
        "number_of_episodes": data.get("number_of_episodes"),
        "poster_url": f"https://image.tmdb.org/t/p/w500{data['poster_path']}" if data.get("poster_path") else None,
        "cast": cast,
        "season_episode_counts": {
            str(se["season_number"]): se["episode_count"]
            for se in data.get("seasons", [])
            if se.get("season_number", 0) >= 1
        },
    }


def _extract_year(date_str: str | None) -> int | None:
    if not date_str:
        return None
    try:
        return int(date_str.split("-")[0])
    except (ValueError, IndexError):
        return None