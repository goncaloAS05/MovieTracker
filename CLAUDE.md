# CLAUDE.md

Guidance for Claude Code when working in this repo. User-facing setup is in
`readme.md`.

## Running and checking changes

- Venv: `~/venvs/singlestore-project` (not `.venv`). Activate it before anything:
  `source ~/venvs/singlestore-project/bin/activate`. The user's shell may have
  another virtualenv on PATH, so confirm with `which python`.
- Run: `uvicorn main:app --reload` (port 8000). For a throwaway test server use
  another port, and stop it with `pkill -f "[u]vicorn main:app --port <port>"`.
  The bracket keeps pkill from matching (and killing) its own shell.
- Quick check without a browser: `fastapi.testclient.TestClient(main.app)`, log
  in by POSTing `APP_USERNAME`/`APP_PASSWORD` from `.env` to `/login`, then GET pages.
- JS syntax: `node --check static/app.js`.
- There are no automated tests. For UI changes, check in a real or headless
  browser at desktop (~1280px) and phone (~390px) widths, in both themes.

## Database: be careful

- The DB is the user's real data (SingleStore, remote). **Never run
  `python db_utils.py` / `create_tables()`**: it DROPS both tables.
- Any test that writes must record what it creates and delete exactly that in a
  `finally` block. Filter cleanup by `date_added >= <test start>`: the user may
  be adding titles in the app at the same time.
- Tables: `titles` (catalogue: one row per TMDB title, `season_episode_counts`
  is a JSON text map `{"1": 10, "2": 8}`) and `watch_status` (the user's list:
  status / rating / `season_progress` / `episode_progress` / `is_favourite`,
  pointing to `titles.id` via `title_id`). The two tables have **separate id
  counters**, so never use a `watch_status.id` as a `titles.id`.
- Each request opens a new connection (`db.get_connection()`), which is slow
  because the DB is remote. Avoid extra queries per page.

## Architecture

- `main.py`: all routes. Lists (`/`, `/watching`) send every row for that status;
  **filtering happens in the browser**, not in SQL.
  - `_resolve_progress()` holds the status/episode rules (Watched → last
    episode of last aired season; earlier episode → Watching; finale →
    Watched). The **same rules are in `static/app.js`** (`initProgressForm`)
    for instant feedback. Change both together.
  - `update_status` redirects back based on the `{type}` path segment
    (`home` / `watching` / `details` / `dashboard`).
  - `/add` returns JSON when sent `X-Requested-With: fetch` (in-page add from
    search cards). Otherwise it redirects.
  - Search with an empty query shows TMDB trending via `_trending_unwatched()`
    (batches of `DISCOVER_BATCH`=30, skips watched titles). `/search/trending`
    returns card HTML for "Load more", with the next offset in `X-Next-Offset`.
- `tmdb.py`: `search`, `trending` (offset-based over TMDB's 20-item pages),
  `get_details` (episode counts), `get_full_details` (details page + cast).
  Seasons with 0 episodes (announced, not aired) must be ignored.
- `templates/`:
  - `_macros.html`: `progress_fields` (status + season/episode pickers),
    `filter_bars` (segmented type control + genre multi-select dropdown),
    `card_data` (data attributes the filters read). Reuse these, don't copy them.
  - `_result_cards.html`: TMDB result cards, used by search, trending and Load more.
  - `_theme_init.html` (inline, in `<head>`, prevents a flash of the wrong theme)
    and `_theme_toggle.html`. Included by `base.html` and `login.html`.
- `static/app.js`: one IIFE with filters (state mirrored in the URL), progress
  forms (guarded by `data-ready` so cards loaded later can be set up too),
  in-page add, load more (skips repeated cards; TMDB trending repeats items
  across pages), theme toggle, back link.

## Styling conventions

- **Colours are CSS variables only.** Light values go on `:root` and dark values
  in BOTH `@media (prefers-color-scheme: dark) :root:not([data-theme="light"])` and
  `:root[data-theme="dark"]`. Any new colour needs all three. No hard-coded
  hex in rules.
- Buttons: `.btn` + `.btn-primary` (main action), `.btn-secondary` (neutral),
  `.btn-ghost` (low emphasis), `.btn-danger` (remove, kept quiet), sizes
  `.btn-sm`/`.btn-lg`. All/Movies/Series uses `.segmented`. Don't add one-off
  button styles or inline `style=""`.
- Use the `hidden` attribute to show/hide things (a global `[hidden]` rule wins
  over `display:flex`).
- Posters are 2:3 (`aspect-ratio`). The card grid uses
  `auto-fill, minmax(210px, 1fr)`, and phone rules are in the `max-width: 650px` block.
- Chart colours: `--series-movie` / `--series-series` (validated categorical
  palette, with separate dark-mode values).

## Working with the user

- Only change what was asked. If you spot an unrelated bug, report it and
  ask. Don't fix it silently (the open ones are in readme "Known issues").
- Read the README/docs before diagnosing setup problems.
- Commit only when asked.
