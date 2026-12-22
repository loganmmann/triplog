# Home page notes

The home page is in `web-shaded/home/`. Decision 19 in `docs/decisions.md` explains why it sits there. The map app in `web-shaded/` is unchanged apart from an embed mode.

## How to run it

The map needs `web-shaded/data/`, which is not in git. See "Map data" below.

```
cd web-shaded && python3 -m http.server 8000
```

- Home page: http://localhost:8000/home/
- Map: http://localhost:8000/

You can also serve the repository root. Then the home page is at `/web-shaded/home/` and the map is at `/web-shaded/`. The links are relative, so they work either way.

The "Start planning" button goes to `../index.html`, which is the map at `web-shaded/index.html`.

On the map page, "LOGAN MANN" links back to the top of the home page with `home/index.html`, and "My Work" links to `home/index.html#my-trips`, which opens the home page at My Trips. The embedded map hides its sidebar, so the band is not affected.

## Map band

The band shows the real map in an iframe at `../index.html?embed`. In embed mode the map hides its sidebar, title and sheet. The iframe ignores the mouse and keyboard, so scrolling over the band scrolls the page. The map fades in once its canvas exists.

## Theme

The toggle in the top right switches between light and dark. It is a button with `role="switch"` and `aria-checked`, so the mouse, Space and Enter all work. The choice is saved in `localStorage` under `triplog-theme`. With no saved choice, the page follows the system setting (`prefers-color-scheme`) and falls back to light.

## Sidebar highlight

`js/sidebar.js` marks "Trip Log" or "My Work" in the sidebar with the `here` class and `aria-current`. The choice is `viewingTrips`, a small function of the My Trips position, the window height, the scroll position and the page height. "My Work" shows when the top of My Trips is above halfway down the window (at most 450 px), or when the page is scrolled to the bottom. `tests/test_home_sidebar.py` checks it.

## My Work scroll

"My Work" in the home sidebar is a link to `#my-trips`, the id of the My Trips section, and keeps `id="navWork"`. The browser does the scrolling. `home.css` turns on `scroll-behavior:smooth` only under `prefers-reduced-motion:no-preference`, so with reduced motion the click jumps. The hash goes into the URL, so Back returns to where you were.

When the page opens with `#my-trips` (a fresh visit, not a reload or Back), the cards are not there yet, so the browser's own jump stops short. `js/landing.js` waits for the trips to load (or fail), then puts the section at the top of the window and keeps it there while the page height changes (fonts, images, a column change). It stops on the first wheel, touch, key press or click, on a hash change, or after 600 ms with no height change, so it never fights a user who scrolls. If the page cannot scroll that far, the section lands as high as the page allows. A click on "My Work" before the trips have loaded also lands there once they do, unless the user scrolls, presses a key or clicks elsewhere after the click. Photo frames have their aspect ratio set, so photos loading later do not change the height.

The highlight is pinned to "My Work" from the click (or from the opening with `#my-trips`) until the first wheel, touch, key press or click elsewhere, or a hash change away from `#my-trips`. After that the normal rule from `viewingTrips` applies. This keeps "My Work" lit through the whole smooth scroll and on a window too tall for the page to scroll to the line.

## Dark band caveat

The map inside the iframe has only a light style. In the dark theme the band darkens it with a CSS filter (`brightness(.78) saturate(.95)`) and puts a darker panel on top. This is close to the mockup, but the map colours are dimmed rather than redrawn, so they are not an exact match.

## Add a trip

Copy the photo into `web-shaded/home/trips/photos/` and add an entry to `web-shaded/home/trips/trips.json`. The steps, the sample entry and the field list are in `web-shaded/home/trips/README.md`.

## Map data

`web-shaded/data/` holds `shaded.json` and `city_boundaries.geojson`. It is generated and listed in `.gitignore`, so a fresh checkout has no map until you create it. Run:

```
uv run python web-shaded/export_shaded_data.py
```

The script reads `data/triplog.duckdb` and copies the boundary file. Use `--db`, `--out` and `--boundaries` to point at other files. Without the data, the map band stays empty and the map page shows an error that names the missing file.

## Tests

`tests/test_home_page.py` checks that the links and assets resolve. `tests/test_home_trips.py` checks `trips.json` and the photos. `tests/test_home_columns.py` checks the column order. `tests/test_home_sidebar.py` checks the sidebar highlight rule. `tests/test_home_landing.py` checks the landing helpers.
