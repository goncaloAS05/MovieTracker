import os
import json
import secrets
from fastapi import FastAPI, Request, Form, status
from fastapi.responses import RedirectResponse, HTMLResponse, JSONResponse
from fastapi.templating import Jinja2Templates
from fastapi.staticfiles import StaticFiles
from itsdangerous import URLSafeSerializer
from dotenv import load_dotenv

import db_utils as db
import tmdb

import db_utils as db
import tmdb

load_dotenv()

app = FastAPI(title="Movie Tracker")
templates = Jinja2Templates(directory="templates")
app.mount("/static", StaticFiles(directory="static"), name="static")

SECRET_KEY = os.getenv("SECRET_KEY", "super-secret-key-change-me")
serializer = URLSafeSerializer(SECRET_KEY)

templates = Jinja2Templates(directory="templates")
app.mount("/static", StaticFiles(directory="static"), name="static")

DEFAULT_USER_ID = int(os.getenv("DEFAULT_USER_ID", "1"))


def _parse_season_data(rows):
    """Turn the stored season_episode_counts JSON text into a dict per row,
    plus a re-serialized copy for embedding in the template as a data attribute."""
    for row in rows:
        raw = row.get("season_episode_counts")
        if isinstance(raw, str) and raw:
            season_map = json.loads(raw)
        elif isinstance(raw, dict):
            season_map = raw
        else:
            season_map = {}
        row["season_episode_counts"] = season_map
        row["season_episode_counts_json"] = json.dumps(season_map)
    return rows

def _split_genres(genre_string):
    return [g.strip() for g in (genre_string or "").split(",") if g.strip()]


def _all_genres(rows):
    """Sorted list of every genre present in rows (for the filter buttons)."""
    return sorted({g for row in rows for g in _split_genres(row.get("genre"))})


def _last_episode(season_map):
    """(last season number, episode count of that season) or (None, None)."""
    # Ignore announced seasons that have no episodes yet
    aired = [int(s) for s, count in (season_map or {}).items() if count and int(count) > 0]
    if not aired:
        return None, None
    last_season = max(aired)
    return last_season, int(season_map[str(last_season)])


def _resolve_progress(status, season, episode, season_map,
                      old_status=None, old_season=None, old_episode=None):
    """Keep a series' status and episode progress consistent.

    - Switching to "watched" fills progress up to the last episode of the last season.
    - Changing progress to anything short of the finale means "watching";
      changing it to the finale means "watched".
    For a brand-new entry (old_status None) any chosen episode counts as a change.
    Returns (status, season, episode)."""
    last_season, last_episode = _last_episode(season_map)
    if not last_season:
        return status, season, episode

    progress_changed = (season, episode or 0) != (old_season, old_episode or 0)
    just_marked_watched = status == "watched" and old_status != "watched"

    if status == "watched" and (just_marked_watched or not progress_changed):
        return status, last_season, last_episode
    if progress_changed and season and episode:
        finale = (season, episode) == (last_season, last_episode)
        return ("watched" if finale else "watching"), season, episode
    return status, season, episode


DISCOVER_BATCH = 30  # trending titles shown per "page" on the search screen


def _statuses_by_tmdb_id():
    """{tmdb_id: status} for everything in the user's list, so search and
    discover results can show "In your list" instead of an Add button."""
    conn = db.get_connection()
    cur = conn.cursor()
    cur.execute(
        """
        SELECT t.tmdb_id, ws.status FROM watch_status ws
        JOIN titles t ON t.id = ws.title_id
        WHERE ws.user_id = %s
        """,
        (DEFAULT_USER_ID,),
    )
    statuses = {tmdb_id: status for tmdb_id, status in cur.fetchall()}
    cur.close()
    conn.close()
    return statuses


def get_current_user(request: Request):
    """Helper to check if the user has a valid login cookie."""
    auth_cookie = request.cookies.get("session")
    if not auth_cookie:
        return None
    try:
        return serializer.loads(auth_cookie)
    except Exception:
        return None

@app.get("/login", response_class=HTMLResponse)
def login_page(request: Request):
    return templates.TemplateResponse("login.html", {"request": request})

@app.post("/login")
def login(request: Request, username: str = Form(...), password: str = Form(...)):
    expected_username = os.getenv("APP_USERNAME")
    expected_password = os.getenv("APP_PASSWORD")

    is_user_valid = secrets.compare_digest(username, expected_username)
    is_pass_valid = secrets.compare_digest(password, expected_password)

    if not (is_user_valid and is_pass_valid):
        return templates.TemplateResponse("login.html", {
            "request": request, 
            "error": "Invalid username or password"
        })

    # Login successful! Set cookie and redirect to main page
    response = RedirectResponse("/", status_code=302)
    session_token = serializer.dumps(username)
    response.set_cookie(key="session", value=session_token, httponly=True)
    return response

@app.get("/logout")
def logout():
    response = RedirectResponse(url="/login")
    response.delete_cookie("session")
    return response

# ---------- Watchlist views ----------

@app.get("/")
def home(request: Request, status: str = "want_to_watch", type: str = "all", genre: str = ""):
    """Show titles filtered by status and media type."""
    user = get_current_user(request)
    if not user:
        return RedirectResponse("/login", status_code=302)

    conn = db.get_connection()
    cur = conn.cursor()

    query = """
        SELECT t.id, t.tmdb_id, t.name, t.type, t.genre, t.release_year, t.total_seasons,
               t.season_episode_counts, t.poster_url, ws.id AS watch_id,
               ws.status, ws.rating, ws.episode_progress, ws.season_progress,
               ws.is_favourite
        FROM watch_status ws
        JOIN titles t ON t.id = ws.title_id
        WHERE ws.user_id = %s AND ws.status = %s
    """
    params = [DEFAULT_USER_ID, status]
    # No type/genre filtering here: all rows are sent once and the filter
    # buttons hide/show cards in the browser (instant, no reload).
    query += " ORDER BY ws.date_added DESC"

    cur.execute(query, tuple(params))
    columns = [c[0] for c in cur.description]
    rows = [dict(zip(columns, row)) for row in cur.fetchall()]
    rows = _parse_season_data(rows)
    available_genres = _all_genres(rows)
    cur.close()
    conn.close()

    return templates.TemplateResponse(
        "index.html",
        {
            "request": request,
            "rows": rows,
            "current_status": status,
            "current_type": type,
            "current_genre": genre,
            "available_genres": available_genres,
            "page_type": "home",
        },
    )


@app.get("/watching")
def watching_list(request: Request, status: str = "watching", type: str = "all", genre: str = ""):
    """Show titles in progress filtered by media type."""
    user = get_current_user(request)
    if not user:
        return RedirectResponse(url="/login", status_code=302)

    conn = db.get_connection()
    cur = conn.cursor()

    query = """
        SELECT t.id, t.tmdb_id, t.name, t.type, t.genre, t.release_year, t.total_seasons,
               t.season_episode_counts, t.poster_url, ws.id AS watch_id,
               ws.status, ws.rating, ws.episode_progress, ws.season_progress,
               ws.is_favourite
        FROM watch_status ws
        JOIN titles t ON t.id = ws.title_id
        WHERE ws.user_id = %s AND ws.status = %s
    """
    params = [DEFAULT_USER_ID, status]
    # No type/genre filtering here: all rows are sent once and the filter
    # buttons hide/show cards in the browser (instant, no reload).
    query += " ORDER BY ws.date_added DESC"

    cur.execute(query, tuple(params))
    columns = [c[0] for c in cur.description]
    rows = [dict(zip(columns, row)) for row in cur.fetchall()]
    rows = _parse_season_data(rows)
    available_genres = _all_genres(rows)
    cur.close()
    conn.close()

    return templates.TemplateResponse(
        "index.html",
        {
            "request": request,
            "rows": rows,
            "current_status": status,
            "current_type": type,
            "current_genre": genre,
            "available_genres": available_genres,
            "page_type": "watching",
        },
    )

@app.post("/watch-status/{watch_id}/update/{type}")
def update_status(
    request: Request,
    watch_id: int,
    type: str,
    status: str = Form(...),
    rating: str = Form(None),
    episode: str = Form(None),
    season: str = Form(None),
    favourite: str = Form(None),
):
    """Move a title between want_to_watch / watching / watched, set a rating, and track episode/season progress + favourite."""
    user = get_current_user(request)
    if not user:
        return RedirectResponse(url="/login", status_code=status.HTTP_302_FOUND)
    

    conn = db.get_connection()
    cur = conn.cursor()
    
    rating_value = int(rating) if rating else None
    episode_value = int(episode) if episode else 0
    season_value = int(season) if season else None
    is_favourite_value = favourite == "on"

    cur.execute(
        """
        SELECT t.type, t.tmdb_id, t.season_episode_counts, ws.status, ws.season_progress, ws.episode_progress
        FROM watch_status ws JOIN titles t ON t.id = ws.title_id
        WHERE ws.id = %s AND ws.user_id = %s
        """,
        (watch_id, DEFAULT_USER_ID),
    )
    current = cur.fetchone()
    if current and current[0] == "series":
        _, _, raw_counts, old_status, old_season, old_episode = current
        season_map = _parse_season_data([{"season_episode_counts": raw_counts}])[0]["season_episode_counts"]
        status, season_value, episode_value = _resolve_progress(
            status, season_value, episode_value, season_map, old_status, old_season, old_episode
        )

    date_watched_clause = ", date_watched = NOW()" if status != "want_to_watch" else ""
    
    cur.execute(
        f"""
        UPDATE watch_status
        SET status = %s, rating = %s, episode_progress = %s, season_progress = %s, is_favourite = %s {date_watched_clause}
        WHERE id = %s AND user_id = %s 
        """,
        (status, rating_value, episode_value, season_value, is_favourite_value, watch_id, DEFAULT_USER_ID),
    )
    cur.close()
    conn.close()
    if type == "details" and current:
        return RedirectResponse(f"/details/{current[0]}/{current[1]}", status_code=303)
    if type == "dashboard":
        return RedirectResponse("/dashboard", status_code=303)
    if type == "watching":
        return RedirectResponse("/watching", status_code=303)
    
    return RedirectResponse("/", status_code=303)


@app.post("/watch-status/{watch_id}/delete/{type}")
def delete_status(request: Request, watch_id: int, type: str):
    user = get_current_user(request)
    if not user:
        return RedirectResponse(url="/login", status_code=status.HTTP_302_FOUND)

    conn = db.get_connection()
    cur = conn.cursor()
    cur.execute(
        "DELETE FROM watch_status WHERE id = %s AND user_id = %s",
        (watch_id, DEFAULT_USER_ID),
    )
    cur.execute(
        "DELETE FROM titles WHERE id = %s",
        (watch_id),
    )
    cur.close()
    conn.close()
    if type == "watching":
        return RedirectResponse("/watching", status_code=303)
    if type == "dashboard":
        return RedirectResponse("/dashboard", status_code=303)
    return RedirectResponse("/", status_code=303)


# ---------- Title details ----------

@app.get("/details/{media_type}/{tmdb_id}")
def title_details(request: Request, media_type: str, tmdb_id: int):
    """Details page for a movie/series: synopsis, cast, genres and rating from
    TMDB, plus the user's own status/rating if it's already in their list."""
    user = get_current_user(request)
    if not user:
        return RedirectResponse(url="/login", status_code=302)

    tmdb_type = "movie" if media_type == "movie" else "tv"
    details = tmdb.get_full_details(tmdb_id, tmdb_type)

    conn = db.get_connection()
    cur = conn.cursor()
    cur.execute(
        """
        SELECT ws.status, ws.rating, ws.season_progress, ws.episode_progress, ws.is_favourite,
               ws.id, t.season_episode_counts
        FROM watch_status ws JOIN titles t ON t.id = ws.title_id
        WHERE t.tmdb_id = %s AND ws.user_id = %s
        """,
        (tmdb_id, DEFAULT_USER_ID),
    )
    found = cur.fetchone()
    cur.close()
    conn.close()

    in_list = None
    if found:
        in_list = dict(zip(
            ("status", "rating", "season_progress", "episode_progress", "is_favourite",
             "watch_id", "season_episode_counts"), found
        ))
        _parse_season_data([in_list])
        # Titles added before season data was stored: fall back to TMDB's
        if not in_list["season_episode_counts"]:
            in_list["season_episode_counts"] = details["season_episode_counts"]
            in_list["season_episode_counts_json"] = json.dumps(details["season_episode_counts"])

    return templates.TemplateResponse(
        "details.html",
        {
            "request": request,
            "d": details,
            "in_list": in_list,
            "seasons_json": json.dumps(details["season_episode_counts"]),
        },
    )


@app.get("/api/seasons/{tmdb_id}")
def season_counts(request: Request, tmdb_id: int):
    """Episode count per season for a series. Used by the search page to fill
    the season/episode pickers only when the user wants to set progress."""
    if not get_current_user(request):
        return JSONResponse({}, status_code=401)
    return JSONResponse(tmdb.get_details(tmdb_id, "tv")["season_episode_counts"])


# ---------- Search / add via TMDB ----------

@app.get("/search")
def search_page(request: Request, q: str = ""):
    user = get_current_user(request)
    if not user:
        return RedirectResponse(url="/login", status_code=status.HTTP_302_FOUND)
    
    in_list = _statuses_by_tmdb_id()
    if q:
        results, next_offset = tmdb.search(q), None
    else:
        # Empty search box: show what's trending on TMDB this week instead
        results, next_offset = _trending_unwatched(0, in_list)
    return templates.TemplateResponse(
        "search.html",
        {
            "request": request,
            "query": q,
            "results": results,
            "in_list": in_list,
            "next_offset": next_offset,
        },
    )


def _trending_unwatched(offset, in_list):
    """Up to DISCOVER_BATCH trending titles starting at `offset` in TMDB's
    trending list, skipping anything already marked as watched. Keeps fetching
    until the batch is full, so hiding watched titles doesn't shrink it.
    Returns (titles, offset to continue from, or None when the list is exhausted)."""
    watched = {tmdb_id for tmdb_id, status in in_list.items() if status == "watched"}
    results, position = [], offset
    for _ in range(5):  # at most 5 TMDB requests per batch
        batch, has_more = tmdb.trending(position, DISCOVER_BATCH)
        for item in batch:
            if item["tmdb_id"] in watched:
                continue
            if len(results) == DISCOVER_BATCH:
                return results, item["position"]  # continue from the first unused one
            results.append(item)
        position += DISCOVER_BATCH
        if not has_more:
            return results, None
        if len(results) == DISCOVER_BATCH:
            return results, position
    return results, position


@app.get("/search/trending")
def trending_more(request: Request, offset: int = 0):
    """Next batch of trending titles, as card HTML for the "Load more" button."""
    if not get_current_user(request):
        return HTMLResponse("", status_code=401)
    in_list = _statuses_by_tmdb_id()
    results, next_offset = _trending_unwatched(offset, in_list)
    response = templates.TemplateResponse(
        "_result_cards.html",
        {"request": request, "results": results, "in_list": in_list},
    )
    # Tell the page where the next batch starts (empty = nothing more to load)
    response.headers["X-Next-Offset"] = str(next_offset) if next_offset is not None else ""
    return response


@app.post("/add")
def add_title(
    request: Request,
    tmdb_id: int = Form(...),
    name: str = Form(...),
    type: str = Form(...),
    genre: str = Form(None),
    release_year: str = Form(None),
    poster_url: str = Form(None),
    status: str = Form("want_to_watch"),
    season: str = Form(None),
    episode: str = Form(None),
):
    """Insert a title (if not already in our DB) and add it to the user's list,
    optionally already as watching/watched with episode progress."""
    user = get_current_user(request)
    if not user:
        return RedirectResponse(url="/login", status_code=302)
    
    conn = db.get_connection()
    cur = conn.cursor()

    cur.execute("SELECT id, season_episode_counts FROM titles WHERE tmdb_id = %s", (tmdb_id,))
    existing = cur.fetchone()

    if existing:
        title_id = existing[0]
        season_episode_counts = _parse_season_data([{"season_episode_counts": existing[1]}])[0]["season_episode_counts"]
    else:
        media_type = "movie" if type == "movie" else "tv"
        details = tmdb.get_details(tmdb_id, media_type)
        season_episode_counts = details.get("season_episode_counts") or {}
        cur.execute(
            """
            INSERT INTO titles (tmdb_id, name, type, genre, release_year,
                                 total_runtime_minutes, total_seasons,
                                 season_episode_counts, poster_url)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (
                tmdb_id, name, type, genre,
                int(release_year) if release_year else None,
                details.get("total_runtime_minutes"),
                details.get("total_seasons"),
                json.dumps(season_episode_counts) if season_episode_counts else None,
                poster_url,
            ),
        )
        cur.execute("SELECT id FROM titles WHERE tmdb_id = %s", (tmdb_id,))
        title_id = cur.fetchone()[0]

    if status not in ("want_to_watch", "watching", "watched"):
        status = "want_to_watch"
    season_value = int(season) if season else None
    episode_value = int(episode) if episode else 0
    if type == "series":
        status, season_value, episode_value = _resolve_progress(
            status, season_value, episode_value, season_episode_counts
        )

    cur.execute(
        f"""
        INSERT INTO watch_status (user_id, title_id, status, season_progress, episode_progress
                                  {", date_watched" if status != "want_to_watch" else ""})
        VALUES (%s, %s, %s, %s, %s {", NOW()" if status != "want_to_watch" else ""})
        """,
        (DEFAULT_USER_ID, title_id, status, season_value, episode_value),
    )
    cur.close()
    conn.close()
    # Added from a card on the search page: stay there, just report the result
    if request.headers.get("X-Requested-With") == "fetch":
        return JSONResponse({"ok": True, "status": status})
    if status == "watching":
        return RedirectResponse("/watching", status_code=303)
    if status == "watched":
        return RedirectResponse("/dashboard", status_code=303)
    return RedirectResponse("/", status_code=303)


# ---------- Dashboard ----------

@app.get("/dashboard")
def dashboard(request: Request, fav_type: str = "all", rest_type: str = "all"):
    user = get_current_user(request)
    if not user:
        return RedirectResponse(url="/login", status_code=status.HTTP_302_FOUND)
    conn = db.get_connection()
    cur = conn.cursor()

    # 1. Genre Statistics (Now including media type)
    cur.execute(
        """
        SELECT t.genre, ws.rating, t.type
        FROM watch_status ws
        JOIN titles t ON t.id = ws.title_id
        WHERE ws.user_id = %s AND ws.status = 'watched' AND t.genre IS NOT NULL
        """,
        (DEFAULT_USER_ID,),
    )
    raw_watched = cur.fetchall()

    # Dictionary to keep track of counts and ratings per genre AND type
    genre_tracker = {}
    
    # Notice we unpack 3 variables now: raw_genre_string, rating, media_type
    for raw_genre_string, rating, media_type in raw_watched:
        individual_genres = [g.strip() for g in raw_genre_string.split(",") if g.strip()]
        
        for genre in individual_genres:
            # We use a tuple of (genre, media_type) as our unique dictionary key
            tracker_key = (genre, media_type)
            
            if tracker_key not in genre_tracker:
                genre_tracker[tracker_key] = {"count": 0, "rating_sum": 0, "rating_count": 0}
            
            genre_tracker[tracker_key]["count"] += 1
            if rating is not None:
                genre_tracker[tracker_key]["rating_sum"] += rating
                genre_tracker[tracker_key]["rating_count"] += 1

    # Convert the dictionary back into a list for the HTML template
    genre_stats = []
    for (genre, media_type), data in genre_tracker.items():
        avg_rating = (data["rating_sum"] / data["rating_count"]) if data["rating_count"] > 0 else None
        # We append the media_type.title() so "movie" becomes "Movie"
        genre_stats.append((genre, media_type.title(), data["count"], avg_rating))
    
    # Sort the list by the highest watch count (the 3rd item in the tuple at index 2)
    genre_stats.sort(key=lambda x: x[2], reverse=True)

    # Per-genre totals for the charts: movie/series counts stacked, and the
    # average rating across both types.
    genre_chart = {}
    for (genre, media_type), data in genre_tracker.items():
        g = genre_chart.setdefault(genre, {"genre": genre, "movie": 0, "series": 0,
                                          "rating_sum": 0, "rating_count": 0})
        g[media_type] += data["count"]
        g["rating_sum"] += data["rating_sum"]
        g["rating_count"] += data["rating_count"]
    genre_chart = sorted(genre_chart.values(), key=lambda g: g["movie"] + g["series"], reverse=True)
    for g in genre_chart:
        g["total"] = g["movie"] + g["series"]
        g["avg_rating"] = g["rating_sum"] / g["rating_count"] if g["rating_count"] else None
    genre_max = max((g["total"] for g in genre_chart), default=0)
    rating_chart = sorted((g for g in genre_chart if g["avg_rating"] is not None),
                          key=lambda g: g["avg_rating"], reverse=True)

    cur.execute(
        """
        SELECT DATE_FORMAT(date_watched, '%%Y-%%m') AS month, COUNT(*) AS count
        FROM watch_status
        WHERE user_id = %s AND status != 'want_to_watch' AND date_watched IS NOT NULL
        GROUP BY month
        ORDER BY month
        """,
        (DEFAULT_USER_ID,),
    )
    monthly_stats = cur.fetchall()
    month_max = max((count for _, count in monthly_stats), default=0)

    # --- Fetch Favourite Titles ---
    fav_query = """
        SELECT t.id, t.tmdb_id, t.name, t.type, t.genre, t.release_year, t.total_seasons,
               t.season_episode_counts, t.poster_url, ws.id AS watch_id,
               ws.status, ws.rating, ws.episode_progress, ws.season_progress,
               ws.is_favourite
        FROM watch_status ws
        JOIN titles t ON t.id = ws.title_id
        WHERE ws.user_id = %s AND ws.is_favourite = TRUE
    """
    fav_params = [DEFAULT_USER_ID]
    fav_query += " ORDER BY ws.date_added DESC"
    
    cur.execute(fav_query, tuple(fav_params))
    columns = [c[0] for c in cur.description]
    favourite_rows = [dict(zip(columns, row)) for row in cur.fetchall()]
    favourite_rows = _parse_season_data(favourite_rows)

    rest_query = """
        SELECT t.id, t.tmdb_id, t.name, t.type, t.genre, t.release_year, t.total_seasons,
               t.season_episode_counts, t.poster_url, ws.id AS watch_id,
               ws.status, ws.rating, ws.episode_progress, ws.season_progress,
               ws.is_favourite
        FROM watch_status ws
        JOIN titles t ON t.id = ws.title_id
        WHERE ws.user_id = %s AND ws.status = 'watched' AND ws.is_favourite = FALSE
    """
    rest_params = [DEFAULT_USER_ID]
    rest_query += " ORDER BY ws.date_added DESC"
    
    cur.execute(rest_query, tuple(rest_params))
    columns = [c[0] for c in cur.description]
    rest_rows = [dict(zip(columns, row)) for row in cur.fetchall()]
    rest_rows = _parse_season_data(rest_rows)
    cur.close()
    conn.close()
    return templates.TemplateResponse(
        "dashboard.html",
        {
            "request": request, 
            "genre_stats": genre_stats, 
            "monthly_stats": monthly_stats, 
            "month_max": month_max,
            "genre_chart": genre_chart,
            "genre_max": genre_max,
            "rating_chart": rating_chart,
            "fav_genres": _all_genres(favourite_rows),
            "rest_genres": _all_genres(rest_rows),
            "favourite_titles": favourite_rows,
            "rest_titles": rest_rows,
            "current_fav_type": fav_type,
            "current_rest_type": rest_type
        },
    )