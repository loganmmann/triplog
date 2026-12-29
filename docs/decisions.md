# TripLog decisions

Lasting decisions for TripLog, with the reason for each. Add a new entry when a decision changes, and mark the old one as superseded instead of rewriting it.

## Data

1. **Photos come from Unsplash.** Unsplash is free and has a public API. Flickr was considered and not used.
2. **Each photo gets a detail lookup.** Unsplash search results are abbreviated and leave out the location, so the pipeline calls `GET /photos/:id` once per photo.
3. **Every API response is kept unchanged** in `raw.api_responses`, so the data can be rebuilt without calling the API again.
4. **No paid services.** Place lookups and boundaries use OpenStreetMap through Nominatim, which is free for light use.

## Cities and locations

5. **Three cities, in this order: Kyoto, Osaka, Tokyo.** Each city is searched by its own name, never "Japan". A photo whose location only says "Japan" is rejected.
6. **Coordinates decide a photo's city,** checked against the city boundary from OpenStreetMap. Photos outside the three cities are rejected.
7. **Each city gets 100 rendered photos,** with at most 10 photos per spot.
8. **A spot is a cluster of locations within 50 m,** with a fixed anchor point.
9. **Approximate pins go at the city centre.** A point shared by 2 or more photos, or a location that is only the city name, is marked approximate and placed at the city's centre point from Nominatim.
10. **For now, approximate photos count toward each city's 100.** Decided on 2026-12-20. This will be revisited once the map is built, if the stacked pins at each city centre look like a problem.
11. **Until grading exists, the order photos were first seen decides which ones render.**

24. **A city stops after 3 search pages in a row with no usable photo.** Decided on 2026-12-23. The city is marked `exhausted` and the pull moves on, so a city may stay below 100. A page whose photos are still waiting for a detail lookup or a place name does not count as empty.

25. **The pull uses all 50 requests an hour.** Decided on 2026-12-23. The earlier limit of 45 kept 5 in reserve. Scheduled runs start 1 hour apart, so the previous run's requests can still count when the next run starts. The run now waits up to 10 minutes in total for them to age out. Before this change it stopped, and many runs made no request.

26. **One city list, in `data/cities.json`.** Decided on 2026-12-23. The names, lookups, OpenStreetMap ids and districts used to sit in several hard-coded lists in `places.py` and `boundaries.py`. Now they come from one file, so the pull, the boundary loader and the cloud jobs share one list. Pull state stays in the database, and a new city still needs a migration.

## Map design

12. **The map is based on a light, paper-like design,** with no contour rings.
13. **Locations are marked with purple teardrop pins.**
14. **The sidebar entry is named "Trip Log".**
15. **Hovering a location name or pin shows a large photo preview.**
16. **Clicking a location opens a panel from the bottom of the screen** that shows all the photos of that location.
17. **Filter tags sit at the top right of the map.** The time-of-day tags are All day, Daylight, Golden hour, and Night. The subject tags are Temples & Shrines, Streets, Nature & Blossoms, and Night. The prototype filters photos using whatever the data supports. No field records when a photo was taken, so time of day is inferred from Unsplash tags and photo descriptions, and subject tags come from the same text. Night is the most reliable inference and golden hour the least. A photo that matches no time-of-day words counts as daylight (decided 2026-12-20).

18. **Eleven more cities: Nagoya, Hiroshima, Nagasaki, Naha, Yokohama, Kobe, Kanazawa, Sendai, Sapporo, Fukuoka and Nara.** Decided on 2026-12-21. They are added by migration 0004 with pull order 4 to 14, in the order of the city list; the numbers only set the order. They stay paused, and the hourly pull skips paused cities. A separate scheduled script will start their pulls. Once their boundaries are loaded, stored photos rejected as outside the target cities are filed under a new city if their coordinates fall inside it.

## Home page

Superseded on 2026-12-28 where decisions 19, 20, 22, and 23 describe file locations or links between the two pages (see decision 27). The entries below record the layout before TripLog and the website were separated. The home page is now in the separate `loganmann-site` repository.

19. **The home page lives inside the map's folder, at `web-shaded/home/`.** Decided on 2026-12-22. The map is served with `web-shaded` as the server root, so the home page has to sit under that root for a relative link to work. Inside `web-shaded`, the map band uses `../index.html?embed` and the "Start planning" button uses `../index.html`. Both are relative, so the pair works from one served root and still works once the site is hosted. The map files are unchanged apart from the embed mode.
    - The map band is the real map in an inert iframe. The map page hides its sidebar, title and sheet when the URL has `?embed`. The iframe takes no pointer input, so a wheel scroll over the band scrolls the home page.
    - The trips data is in `web-shaded/home/trips/trips.json`, with the photos in `web-shaded/home/trips/photos/`. The trip count comes from the file.
    - The My Trips columns are round robin in file order. On wide windows (1180 px and wider) there are three columns: the first trip goes in the left column, the second in the middle, the third in the right, and the fourth starts again on the left. From 600 px there are two columns and below 600 px there is one, in the same file order.
    - Serve with `cd web-shaded && python3 -m http.server 8000`. The home page is at `http://localhost:8000/home/` and the map is at `http://localhost:8000/`. Serving the repository root also works, with the home page at `/web-shaded/home/`.
20. **On the map page, "LOGAN MANN" and "My Work" go back to the home page.** Decided on 2026-12-22. Both link to `home/index.html`, a relative link like "Start planning", so it works with `web-shaded` or the repository root as the server root. "My Work" is now a link inside its `<h2>`, so it keeps its look and the keyboard can reach it. The other sidebar links are unchanged.
21. **The home page sidebar highlights the section in view.** Decided on 2026-12-22. "Trip Log" is highlighted at the top. "My Work" is highlighted once the top of My Trips reaches halfway down the window (never lower than 450 px), and also when the page is scrolled to the very bottom, so a short page still ends on "My Work". Only one item is highlighted, and `aria-current` moves with it.
    - It is one rule, worked out from the scroll position each time, with no second line to disagree with it, so it cannot flicker at the boundary. Halfway is where the My Trips heading and the first cards are on screen and the map band is leaving. The 450 px limit keeps a very tall window from showing "My Work" at the top of the page.
    - The page rechecks on scroll, on resize and when the page height changes (trips loading or failing to load), so a restored scroll position after a reload, keyboard focus scrolling and a short page all give the right item.

22. **Clicking "My Work" scrolls to My Trips, on the home page and from the map.** Decided on 2026-12-22. On the home page "My Work" is a link to `#my-trips`, so the browser scrolls there smoothly, the address shows the hash, and Back works. With reduced motion set, the page jumps instead. On the map page "My Work" links to `home/index.html#my-trips`, and "LOGAN MANN" still opens the top of the home page.
    - The trips load after the page does, so the browser's jump to the hash would stop short. When the home page opens with `#my-trips`, a small helper waits for the trips to load or fail, puts My Trips at the top of the window, and keeps it there while the page height settles. It lets go as soon as the visitor scrolls, presses a key or clicks. Reloads and Back keep the browser's own scroll position. A click on "My Work" before the trips load gets the same treatment, so it still ends at My Trips.
    - "My Work" is highlighted from the click and stays highlighted until the visitor scrolls or goes elsewhere, then the rule from decision 21 takes over. Without this, a tall window where the page cannot scroll far enough would leave "Trip Log" highlighted after clicking "My Work".
23. **The home page opens on a full-screen photo cover with a top bar, and the sidebar is gone.** Decided on 2026-12-22. The page runs cover, My Work, then Trip Log, following the final4 mockup. Decisions 21 and 22 describe the sidebar and its highlight, which the top bar replaces. The link targets in decision 22 still hold.
    - The cover shows the photos in `web-shaded/home/cover/slides.json`, one editable list, with a photo, a location and an optional position for each. The slides move on a sliding track every 7 seconds and loop, and an arrow or dot click restarts the 7 seconds.
    - The fixed top bar holds LOGAN MANN, "Travel Photography", My Work, Trip Log, About, Contact and the theme toggle. One celadon line sits under the section in view. The rule is the mockup's: the cover below half a cover height, Trip Log once its top is above 45% of the window, otherwise My Work. A click pins the line to the clicked item until the page is scrolled again, so it does not bounce at the end of a short page.
    - The top bar is 72 px tall, so My Work and Trip Log scroll to 72 px below the window top. The landing helper from decision 22 uses the same 72 px, so opening with `#my-trips`, or clicking My Work before the trips load, ends where a click in the bar does.
    - The home page content is padded by `max(64px, (100vw - 1240px) / 2)` on each side, and the map band still runs edge to edge.

## Repository layout

27. **TripLog and the website are separate repositories.** Decided on 2026-12-28. This repository holds the pipeline, dbt models, and map. The `loganmann-site` repository holds the home page. Both are served from one site: the website at `loganmann.com/` and the map at `loganmann.com/triplog/`. On the map, "LOGAN MANN" links to `/` and "My Work" links to `/#my-trips`. The map keeps its `?embed` mode for the website's map band.

## Open

- How photos will be graded.
- Whether approximate photos should keep counting toward the 100, after the map is reviewed (see 10).
