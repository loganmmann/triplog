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

The toggle in the top bar switches between light and dark. It is a button with `role="switch"` and `aria-checked`, so the mouse, Space and Enter all work. The choice is saved in `localStorage` under `triplog-theme`. With no saved choice, the page follows the system setting (`prefers-color-scheme`) and falls back to light.

## Page order

Full-screen cover, then My Work (the trips gallery, `id="my-trips"`), then Trip Log (`id="trip-log"`, the "Travel Photography" eyebrow, the title, the intro and the map band). There is no sidebar. Content is padded left and right by `--pad`, which is `max(64px, (100vw - 1240px) / 2)` (40 px under 900 px wide, 20 px under 600 px). The map band panel uses the same `--pad` and the band runs edge to edge.

## Cover and slides

The cover is 100vh (at least 640 px) and shows the photos in `web-shaded/home/cover/slides.json`, in order. `js/cover.js` builds the track, one dot per photo, the location label and the arrows from that file. Every 7 seconds the track slides left by one photo (0.9 s, no crossfade) and it loops from the last photo back to the first. An arrow or dot click moves the track and restarts the 7 seconds. The label fades out, changes text after 450 ms and fades back in. With reduced motion the slide and the label change at once, and the label is always left visible, even if a fade was under way when the setting changed.

To change the slides, edit `slides.json` and put the photo in `cover/photos/`. Each entry has `photo` (file name), `location` (label) and an optional `position` such as `"50% 40%"`. `cover/README.md` has an example. A list of one photo shows no arrows or dots. If the file cannot be loaded or is invalid, the cover stays black without arrows, dots or label, and the console shows one message that names the file.

## Top bar and underline

`js/nav.js` runs the fixed 72 px top bar. It is transparent over the cover and turns solid (blurred, dark or white by theme) once the page is scrolled past the cover height minus 80 px. The theme toggle lives in the bar. It is glassy over the cover and takes the normal toggle look when the bar is solid.

One celadon line slides under the item in view, and that item gets `aria-current="page"`. The rule, `activeSection`, is: the cover item ("Travel Photography") while `scrollY` is under half the cover height, otherwise Trip Log when the top of the Trip Log section is above 45% of the window height, otherwise My Work. The line is placed again on scroll, resize, font load and any page height change.

Clicking My Work or Trip Log scrolls so that section's top sits 72 px below the window top, just under the bar (smooth, or instant with reduced motion). LOGAN MANN and "Travel Photography" scroll to the top. After a click the keyboard continues from that section, so the next Tab goes to its first control rather than back to the cover. The bar items do not change the URL. The clicked section takes focus without scrolling (`tabindex="-1"`), and `:focus-visible` draws no ring on it. LOGAN MANN and Travel Photography hand focus to the cover. A click pins the line to the clicked item. The pin ends when the scroll has stopped and the page is then scrolled again, so the line neither flickers during the scroll nor jumps away at the end of a short page. About and Contact are placeholders (`href="#"`).

Under 1100 px the bar text is smaller. Under 900 px "Travel Photography" is hidden (LOGAN MANN still goes to the top). Under 600 px About, Contact and the "Scroll" cue are hidden.

## My Work scroll

My Work in the bar links to `#my-trips`, and `js/nav.js` does the scrolling so the gallery stops 72 px below the window top. `scroll-padding-top:72px` on `html` gives the same stop to the browser's own anchor jump and keeps a control focused with the keyboard (Shift+Tab, Tab) from sitting under the bar. The map page link ("My Work" to `home/index.html#my-trips`) and the bar land in the same place. The map's "LOGAN MANN" link opens the top of the page.

When the page opens with `#my-trips` (a fresh visit, not a reload or Back), the cards are not there yet, so the page height changes after the jump. `js/landing.js` waits for the trips to load (or fail), then puts the section 72 px below the window top (`BAR_HEIGHT`, passed to `landingGap` as `offset`) and keeps it there while the page height changes (fonts, images, a column change). It stops on the first wheel, touch, key press or click, on a hash change, or after 600 ms with no height change. If the page cannot scroll that far, the section lands as high as the page allows. A click on My Work or Trip Log before the trips have loaded also lands on that section once they do. `trackLandingIntent` follows this from page start. The last link clicked wins, and any wheel, touch, key press or click that is not on one of those links cancels it, whether it happens before or after the trips arrive.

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

`tests/test_home_page.py` checks that the links and assets resolve and that the sidebar is gone. `tests/test_home_trips.py` checks `trips.json` and the photos. `tests/test_home_columns.py` checks the column order. `tests/test_home_cover.py` checks `slides.json`, that every listed photo exists and the file parser. `tests/test_home_nav.py` checks the underline rule and the solid bar. `tests/test_home_landing.py` checks the landing helpers, including the 72 px offset.
