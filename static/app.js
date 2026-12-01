/* Shared front-end behaviour for Movie Tracker.
 *
 * 1. Filters: Movies/Series + genre dropdown hide/show cards that are already on
 *    the page, so filtering is instant (no request to the server). The choice is
 *    mirrored in the URL so a reload or the back button keeps it.
 * 2. Progress forms: keep status and season/episode in sync while editing
 *    (the server applies the same rules on save):
 *      - choosing "Watched" jumps to the last episode of the last season
 *      - picking an episode before the finale sets "Watching", the finale "Watched"
 *    Search results load their season data from /api/seasons/<id> only when needed.
 */
(function () {
    'use strict';

    // ---------- Filters ----------

    function initFilterScope(scope) {
        var typeBar = scope.querySelector('[data-type-param]');
        if (!typeBar) return;
        var dropdown = scope.querySelector('[data-genre-param]');
        var typeParam = typeBar.dataset.typeParam;
        var genreParam = dropdown ? dropdown.dataset.genreParam : null;
        var checkboxes = dropdown ? Array.prototype.slice.call(dropdown.querySelectorAll('[data-filter-genre]')) : [];
        var cards = Array.prototype.slice.call(scope.querySelectorAll('.card[data-type]'));
        var emptyMsg = scope.querySelector('.filter-empty');

        // Genres are repeated in the URL: ?genre=Drama&genre=Comedy
        var params = new URLSearchParams(location.search);
        var state = {
            type: params.get(typeParam) || 'all',
            genres: genreParam ? params.getAll(genreParam) : []
        };

        function genresOf(card) {
            return card.dataset.genres ? card.dataset.genres.split('|') : [];
        }
        function typeMatches(card) {
            return state.type === 'all' || card.dataset.type === state.type;
        }
        function genreMatches(card) {
            if (!state.genres.length) return true;
            var own = genresOf(card);
            return state.genres.some(function (g) { return own.indexOf(g) !== -1; });
        }

        function apply() {
            var visible = 0;
            cards.forEach(function (card) {
                var show = typeMatches(card) && genreMatches(card);
                card.hidden = !show;
                if (show) visible++;
            });

            typeBar.querySelectorAll('[data-filter-type]').forEach(function (btn) {
                var on = btn.dataset.filterType === state.type;
                btn.classList.toggle('active', on);
                btn.setAttribute('aria-pressed', on);
            });

            if (dropdown) {
                // Only offer genres that exist for the selected type (keep ticked ones visible)
                var available = {};
                cards.forEach(function (card) {
                    if (typeMatches(card)) genresOf(card).forEach(function (g) { available[g] = true; });
                });
                checkboxes.forEach(function (cb) {
                    cb.checked = state.genres.indexOf(cb.value) !== -1;
                    cb.closest('.dropdown-option').hidden = !available[cb.value] && !cb.checked;
                });
                var n = state.genres.length;
                dropdown.querySelector('.dropdown-label').textContent =
                    n === 0 ? 'All genres' : n === 1 ? state.genres[0] : n + ' genres';
                dropdown.classList.toggle('has-selection', n > 0);
            }

            if (emptyMsg) emptyMsg.hidden = visible > 0 || cards.length === 0;

            var url = new URLSearchParams(location.search);
            if (state.type === 'all') url.delete(typeParam); else url.set(typeParam, state.type);
            if (genreParam) {
                url.delete(genreParam);
                state.genres.forEach(function (g) { url.append(genreParam, g); });
            }
            var qs = url.toString();
            history.replaceState(null, '', location.pathname + (qs ? '?' + qs : '') + location.hash);
        }

        typeBar.addEventListener('click', function (e) {
            var btn = e.target.closest('[data-filter-type]');
            if (!btn) return;
            state.type = btn.dataset.filterType;
            apply();
        });

        if (dropdown) {
            dropdown.addEventListener('change', function (e) {
                if (!e.target.matches('[data-filter-genre]')) return;
                state.genres = checkboxes.filter(function (cb) { return cb.checked; })
                                         .map(function (cb) { return cb.value; });
                apply();
            });
            dropdown.querySelector('[data-genre-clear]').addEventListener('click', function () {
                state.genres = [];
                apply();
            });
        }

        apply();
    }

    // Close open dropdowns when clicking outside them or pressing Escape
    document.addEventListener('click', function (e) {
        document.querySelectorAll('details.dropdown[open]').forEach(function (d) {
            if (!d.contains(e.target)) d.open = false;
        });
    });
    document.addEventListener('keydown', function (e) {
        if (e.key !== 'Escape') return;
        document.querySelectorAll('details.dropdown[open]').forEach(function (d) {
            d.open = false;
            d.querySelector('summary').focus();
        });
    });

    // ---------- Day / night theme ----------
    // The saved choice is applied by a tiny inline script in <head> (so there's no
    // flash of the wrong theme); this just wires up the toggle button.

    function currentTheme() {
        var set = document.documentElement.getAttribute('data-theme');
        if (set) return set;
        return window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light';
    }

    document.querySelectorAll('[data-theme-toggle]').forEach(function (btn) {
        function sync() {
            var dark = currentTheme() === 'dark';
            btn.setAttribute('aria-pressed', dark);
            btn.setAttribute('aria-label', dark ? 'Switch to day mode' : 'Switch to night mode');
            btn.title = btn.getAttribute('aria-label');
        }
        btn.addEventListener('click', function () {
            var next = currentTheme() === 'dark' ? 'light' : 'dark';
            document.documentElement.setAttribute('data-theme', next);
            try { localStorage.setItem('theme', next); } catch (e) { /* private mode */ }
            sync();
        });
        sync();
    });

    // ---------- Back link ----------
    // Go back if we came from inside the app, otherwise fall back to its href.

    document.querySelectorAll('[data-back]').forEach(function (link) {
        link.addEventListener('click', function (e) {
            if (document.referrer && new URL(document.referrer).origin === location.origin && history.length > 1) {
                e.preventDefault();
                history.back();
            }
        });
    });

    // ---------- Progress forms ----------

    function option(value, text, selected) {
        var opt = document.createElement('option');
        opt.value = value;
        opt.textContent = text;
        if (selected) opt.selected = true;
        return opt;
    }

    function initProgressForm(form) {
        if (form.dataset.ready) return;   // already set up
        form.dataset.ready = '1';
        var statusSelect = form.querySelector('.status-select');
        var seasonSelect = form.querySelector('.season-select');
        var episodeSelect = form.querySelector('.episode-select');
        var progressFields = form.querySelector('.progress-fields');
        if (!statusSelect) return;

        var counts = null;   // {"1": 10, "2": 8}
        var loading = null;  // pending fetch for lazy season data

        function setCounts(data) {
            // Drop announced seasons that have no episodes yet
            counts = {};
            Object.keys(data || {}).forEach(function (s) {
                if (Number(data[s]) > 0) counts[s] = Number(data[s]);
            });
        }

        function lastSeason() {
            var seasons = Object.keys(counts || {}).map(Number);
            return seasons.length ? String(Math.max.apply(null, seasons)) : '';
        }

        function fillEpisodes(season, selected) {
            episodeSelect.innerHTML = '';
            episodeSelect.appendChild(option('', '—'));
            var n = counts && counts[season];
            for (var i = 1; i <= (n || 0); i++) {
                episodeSelect.appendChild(option(i, i, String(i) === String(selected)));
            }
        }

        function fillSeasons(selectedSeason, selectedEpisode) {
            seasonSelect.innerHTML = '';
            seasonSelect.appendChild(option('', '—'));
            Object.keys(counts).sort(function (a, b) { return a - b; }).forEach(function (s) {
                seasonSelect.appendChild(option(s, s, String(s) === String(selectedSeason)));
            });
            fillEpisodes(seasonSelect.value, selectedEpisode);
        }

        function ensureCounts() {
            if (counts) return Promise.resolve(counts);
            if (loading) return loading;
            seasonSelect.disabled = episodeSelect.disabled = true;
            loading = fetch(seasonSelect.dataset.lazy, { credentials: 'same-origin' })
                .then(function (r) { return r.ok ? r.json() : {}; })
                .catch(function () { return {}; })
                .then(function (data) {
                    setCounts(data);
                    seasonSelect.disabled = episodeSelect.disabled = false;
                    fillSeasons('', '');
                    return counts;
                });
            return loading;
        }

        function syncStatusFromEpisode() {
            if (!seasonSelect.value || !episodeSelect.value) return;
            var finale = seasonSelect.value === lastSeason() &&
                         episodeSelect.value === String(counts[lastSeason()]);
            statusSelect.value = finale ? 'watched' : 'watching';
        }

        function showProgressIfNeeded() {
            if (progressFields && progressFields.hasAttribute('data-hide-until-progress')) {
                progressFields.hidden = statusSelect.value === 'want_to_watch';
            }
        }

        if (seasonSelect && episodeSelect) {
            if (!seasonSelect.dataset.lazy) {
                setCounts(JSON.parse(seasonSelect.dataset.episodes || '{}'));
                var curSeason = seasonSelect.dataset.current, curEpisode = episodeSelect.dataset.current;
                // Marked watched before episode tracking existed: show it as fully watched
                if (statusSelect.value === 'watched' && !curSeason && lastSeason()) {
                    curSeason = lastSeason();
                    curEpisode = counts[curSeason];
                }
                fillSeasons(curSeason, curEpisode);
            }

            seasonSelect.addEventListener('change', function () {
                fillEpisodes(seasonSelect.value, '');
            });
            episodeSelect.addEventListener('change', syncStatusFromEpisode);
        }

        statusSelect.addEventListener('change', function () {
            showProgressIfNeeded();
            if (!seasonSelect || !episodeSelect) return;
            var wantsProgress = statusSelect.value !== 'want_to_watch';
            if (!wantsProgress && !counts) return;
            ensureCounts().then(function () {
                if (statusSelect.value === 'watched' && lastSeason()) {
                    seasonSelect.value = lastSeason();
                    fillEpisodes(lastSeason(), counts[lastSeason()]);
                }
            });
        });
    }

    // ---------- Add from a card without leaving the page ----------
    // The card turns "in list" coloured and the form becomes a badge.

    var STATUS_NAMES = { want_to_watch: 'Want to watch', watching: 'Watching', watched: 'Watched' };

    document.addEventListener('submit', function (e) {
        var form = e.target;
        if (!form.matches('form[data-ajax-add]')) return;
        e.preventDefault();
        var button = form.querySelector('button[type=submit]');
        if (button.disabled) return;
        button.disabled = true;
        button.textContent = 'Adding…';

        fetch(form.action, {
            method: 'POST',
            body: new FormData(form),
            headers: { 'X-Requested-With': 'fetch' },
            credentials: 'same-origin'
        })
            .then(function (r) {
                if (r.redirected && r.url.indexOf('/login') !== -1) {
                    location.href = r.url;   // session expired
                    throw new Error('login');
                }
                if (!r.ok) throw new Error('HTTP ' + r.status);
                return r.json();
            })
            .then(function (res) {
                var card = form.closest('.card');
                var detailsLink = card.querySelector('.poster-link');
                var badge = document.createElement('a');
                badge.className = 'in-list-badge';
                badge.href = detailsLink ? detailsLink.getAttribute('href') : '#';
                badge.title = 'Added to your list';
                badge.textContent = '✓ ' + (STATUS_NAMES[res.status] || res.status);
                form.replaceWith(badge);
                card.classList.add('in-list', 'just-added');
            })
            .catch(function (err) {
                if (err.message === 'login') return;
                button.disabled = false;
                button.textContent = 'Try again';
            });
    });

    // ---------- Load more (discover) ----------
    // Fetches the next batch of cards as HTML and appends it to the grid.

    document.querySelectorAll('[data-load-more]').forEach(function (btn) {
        var grid = document.querySelector(btn.dataset.target);
        var label = btn.textContent.trim();
        btn.addEventListener('click', function () {
            btn.disabled = true;
            btn.textContent = 'Loading…';
            fetch(btn.dataset.url + '?offset=' + encodeURIComponent(btn.dataset.offset), { credentials: 'same-origin' })
                .then(function (r) {
                    if (!r.ok) throw new Error('HTTP ' + r.status);
                    var next = r.headers.get('X-Next-Offset');
                    return r.text().then(function (html) { return { html: html, next: next }; });
                })
                .then(function (res) {
                    var tmp = document.createElement('div');
                    tmp.innerHTML = res.html;
                    // TMDB's trending order shifts between requests, so a title can
                    // show up in two batches; skip cards that are already on the page.
                    var seen = {};
                    grid.querySelectorAll('.card[data-key]').forEach(function (c) { seen[c.dataset.key] = true; });
                    var first = null;
                    Array.prototype.slice.call(tmp.children).forEach(function (card) {
                        if (card.dataset.key && seen[card.dataset.key]) return;
                        seen[card.dataset.key] = true;
                        grid.appendChild(card);
                        if (!first) first = card;
                    });
                    grid.querySelectorAll('form.progress-form').forEach(initProgressForm);
                    if (res.next) {
                        btn.dataset.offset = res.next;
                        btn.disabled = false;
                        btn.textContent = label;
                    } else {
                        btn.closest('.load-more').remove();
                    }
                    if (first) first.querySelector('a').focus({ preventScroll: true });
                })
                .catch(function () {
                    btn.disabled = false;
                    btn.textContent = 'Couldn\'t load, try again';
                });
        });
    });

    document.querySelectorAll('.filter-scope').forEach(initFilterScope);
    document.querySelectorAll('form.progress-form').forEach(initProgressForm);
})();
