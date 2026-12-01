# Movie Tracker

A small FastAPI + SingleStore app for tracking movies/series you want to
watch, are watching, or have watched. Titles, posters, cast and trending
lists come from TMDB. It's a single-user hobby app.

## Features

- **Watchlist / Watching**: poster grid with instant Movies/Series and
  multi-genre filters, season + episode progress, rating and favourites.
  Status and progress stay consistent: marking a series *Watched* fills in the
  last episode; picking an earlier episode sets it to *Watching*.
- **Search**: with an empty search box it shows what's trending on TMDB this
  week (30 at a time, with *Load more*), hiding titles you've already watched.
  Adding a title keeps you on the page and colours its card.
- **Details page**: synopsis, cast, genres and TMDB rating, plus your own
  status/progress/rating, editable in place.
- **Dashboard**: charts of watched titles per genre, average rating per genre
  and watched per month, plus your favourites and watched titles.
- **Day / night mode**: toggle in the header (follows your device setting
  until you choose).

## Setup

You need Python 3.10+, a SingleStore database and a free TMDB API key.

1. **Create and activate a virtual environment**
   ```bash
   python3 -m venv ~/venvs/singlestore-project
   source ~/venvs/singlestore-project/bin/activate
   ```
   Check it's really active: `which python` should print
   `~/venvs/singlestore-project/bin/python`. If your shell profile activates
   another virtualenv automatically, that one may win and you'll get
   `ModuleNotFoundError: No module named 'fastapi'` (see Troubleshooting).

2. **Install dependencies**
   ```bash
   pip install -r requirements.txt
   ```

3. **Configure `.env`**
   ```bash
   cp .env.example .env
   ```
   Then fill in **every** value:

   | Key | What it is |
   |---|---|
   | `S2_HOST`, `S2_PORT`, `S2_USER`, `S2_PASSWORD`, `S2_DATABASE` | SingleStore connection. `S2_PORT` must not be left empty (usually `3306`). |
   | `APP_USERNAME`, `APP_PASSWORD` | The login for the app's sign-in page. |
   | `TMDB_API_KEY` | From https://www.themoviedb.org/settings/api |
   | `DEFAULT_USER_ID` | The user id all list entries belong to (`1`). |
   | `SECRET_KEY` *(optional)* | Signs the login cookie. Set it to a long random string. |

4. **Create the tables (first run only)**
   ```bash
   python db_utils.py
   ```
   > ⚠️ This **drops and recreates** the `titles` and `watch_status` tables.
   > Running it again deletes all your data. Skip this step if the tables
   > already exist.

5. **Run the app**
   ```bash
   uvicorn main:app --reload
   ```
   and open http://127.0.0.1:8000. Always start it from the activated venv.

## Troubleshooting

| Error | Cause / fix |
|---|---|
| `ModuleNotFoundError: No module named 'fastapi'` | The app is running with a Python from a different environment. Activate the venv (step 1) and check `which python` / `which uvicorn`. In VS Code, also pick `~/venvs/singlestore-project/bin/python` via *Python: Select Interpreter*. |
| `ValueError: invalid literal for int() with base 10: ''` | A numeric value in `.env` is empty, usually `S2_PORT`. |
| Login page keeps rejecting you | Check `APP_USERNAME` / `APP_PASSWORD` in `.env`. |

## Project layout

- `main.py`: FastAPI routes (lists, details, search/trending, add/update/remove, dashboard)
- `tmdb.py`: TMDB API client (search, trending, details, season episode counts)
- `db_utils.py`: SingleStore connection helper and table creation
- `models.py`: Pydantic models (not used by the routes yet)
- `templates/`: Jinja2 pages; files starting with `_` are shared partials/macros
- `static/style.css`: all styling, including day/night colour variables
- `static/app.js`: browser behaviour (filters, progress sync, in-page add, load more, theme toggle)

## Known issues

- **Remove can delete the wrong title.** `delete_status` deletes from `titles`
  using the watch-status id, not the entry's `title_id`.
- **Duplicates are possible.** `/add` doesn't check whether the title is already
  in your list (the search page hides the Add button for those, but the server
  still accepts it).
- **An expired login crashes Save.** In `update_status` the `status` form field
  shadows FastAPI's `status` module, so the login redirect raises instead.

## Next steps / ideas

- Fix the known issues above
- "For you" recommendations from your most-watched genres
- Real multi-user auth (currently a single `DEFAULT_USER_ID`)
