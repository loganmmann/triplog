# TripLog data model v3.1 and hourly pull

This document describes the schema v3.1 tables and the hourly pull.

## Commands

Run from the repository root.

| Command | What it does | API calls |
| --- | --- | --- |
| `uv run python -m triplog.migrate` | Applies each file in `migrations/` once, in file-name order, and records it in `ops.schema_migrations`. Safe to repeat. | none |
| `uv run python -m triplog.boundaries [--districts] [--from-dir DIR] [--missing-only]` | One-time load of city (and ward) boundaries from OpenStreetMap through Nominatim, at most 1 request per second, cached in `ops.geocode_cache`. `--from-dir` reads saved answers instead. `--missing-only` skips cities whose boundary is already stored, so Kyoto, Osaka and Tokyo are left unchanged. | Nominatim only |
| `uv run python -m triplog.backfill [--data-dir data]` | Imports saved search and detail files, marks SAMPLE rows, copies `data/request_log.json`, validates and assigns spots. Safe to repeat. | none |
| `uv run python -m triplog.hourly [--dry-run] [--max-requests N] [--scheduled] [--no-nominatim]` | One hourly pull. | Unsplash, at most 50 per rolling hour |
| `uv run python -m triplog.tags [--dry-run] [--all]` | Tags photos with a saved detail: time of day and six subjects. Writes `core.photo_tags`, `core.photo_tag_matches` and `ops.tag_rules`. Skips photos whose text has not changed. `--all` retags every photo. | none |
| `uv run python web-shaded/build_city_boundaries.py [--db FILE] [--out FILE]` | Builds `web-shaded/data/city_boundaries.geojson` from `core.cities`. Opens the database read-only. Exits with 1 and writes nothing if a city has no stored boundary. | none |

The old commands `triplog fetch`, `triplog load` and `triplog report` are unchanged. `triplog load` still replaces `raw.unsplash_photos`, which the new tables do not depend on.

## What the migration adds

Schemas `core` and `ops`, and `raw.api_responses`. It only adds objects and drops nothing. The legacy table `raw.unsplash_photos` and the existing dbt views stay as they are.

- `core.cities` holds the cities in pull order: Kyoto, Osaka and Tokyo, then Nagoya, Hiroshima, Nagasaki, Naha, Yokohama, Kobe, Kanazawa, Sendai, Sapporo, Fukuoka and Nara, with target 100, 10 photos per spot, a 50 m spot radius, the boundary and the centre point.
- `core.districts` holds the wards, with boundaries.
- `core.locations` holds one row per pin. `core.spots` holds the 50 m clusters with fixed anchors.
- `core.photos` holds one row per photo, upserted by `photo_id`.
- `core.photo_discoveries` records which search and page found each photo.
- `core.photo_grades` and `ops.render_settings` are for later grading.
- `raw.api_responses` keeps every response, append-only.
- `ops.city_pull_state`, `ops.pull_runs`, `ops.api_requests`, `ops.geocode_cache` and `ops.schema_migrations` hold the scheduler state.
- Views: `core.photo_active_grade`, `core.photo_current_grade`, `core.photo_render_status`, `core.photo_target_status`, `core.map_photos`, `core.hidden_photos`, `core.photo_display`, `ops.unsplash_requests_last_hour`, `ops.city_progress`, `ops.city_provenance`.

## Later migrations

- `0003_photo_tags.sql` adds `core.photo_tags`, `core.photo_tag_matches` and `ops.tag_rules`, and adds the tag columns to the end of `core.map_photos`. Tags are separate from the hourly pull: the pull does not write them, so photos it adds have no tags until `triplog.tags` runs. Untagged photos show a null `time_of_day` and false subjects in `core.map_photos`.
- `0004_add_eleven_cities.sql` inserts the 11 cities named above, with pull order 4 to 14, the decided order, and the same limits as the first three. Their pull state starts as `paused` and stays paused until a separate scheduled script starts their pulls. It only inserts rows and does not change Kyoto, Osaka or Tokyo. It is numbered 0004 because 0003 is the photo tags migration. The runner skips migration ids already recorded, so it also works on a database where 0003 is recorded.
- The new cities have no boundary or centre until `boundaries --missing-only` runs.

## City list

`data/cities.json` holds the city list, in pull order. Each entry has the city's id, its English and Japanese names, the Nominatim field used to look it up, its OpenStreetMap relation id, the names that identify it in photo text, and, for some cities, prefecture names and districts. `src/triplog/cities.py` loads it, and `places.py` and `boundaries.py` read the names, lookups and districts from it.

The database holds each city's pull order, limits and pull state. Migrations 0002 and 0004 seed them. Editing the file does not add a city to an existing database. A new city also needs a migration. `tests/test_cities.py` fails if the file and the migrations differ.

## Rules used by the pull and the backfill

- Cities are searched in pull order, skipping paused cities. Each is searched by its own name, never "Japan", with 30 results per page. The next page is kept in `ops.city_pull_state`.
- Pending detail lookups run before a new search page. Each new photo gets one lookup. A 404 sets `detail_status = 'not_found'` and is never retried.
- At most 50 Unsplash requests in any rolling hour, counted in `ops.api_requests` across runs. `--max-requests` can only lower this. A run also stops when Unsplash reports 0 requests left, and never retries. A 403 or 429 stops the run with no retry. Anything else that uses the same Unsplash key, such as `triplog fetch`, shares the 50.
- Scheduled runs start 1 hour apart, so the previous run's requests can still be inside the hour. When that count is at the limit, the run waits until a request turns 1 hour old and then carries on. The waits add up to at most 600 seconds per run, and the summary shows them as `waited_seconds`. If the wait would go past that, or Unsplash reports 0 requests left, the run stops as before.
- A city stops after 3 search pages in a row with no usable photo (`MAX_EMPTY_PAGES_IN_A_ROW`). A page is usable if one of its photos is usable and filed under the searched city. A page with a photo still `pending` (no detail yet, or a place name waiting for Nominatim) is not empty and restarts the count. The rule is checked first in each step, before any request, on the current city only, using `core.photo_discoveries`. The run lists these cities in `stalled_cities`.
- Photos found only by exhausted cities stay `pending` and are not looked up. If a later city's search finds one of them, the pull looks it up then.
- A lock file (`<database>.pull.lock`) stops overlapping runs. A lock older than 2 hours is treated as left by a crashed run.
- Coordinates decide the city, by point-in-polygon against the city boundaries. Photos outside every city that has a boundary are rejected as `outside_target_cities`.
- A location that is only "Japan", in any language, is rejected as `country_only`. No location at all is `no_location`.
- A point shared by 2 or more photos, or a location that is only the city name, becomes an approximate pin at the city centre.
- Spots use 50 m leader clustering with fixed anchors. Existing assignments are never changed.
- SAMPLE photos (ids starting with SAMPLE, or rows loaded from `data/sample`) are rejected as `sample_data`. They never count toward a target and never render.
- The pull never searches a city that has no boundary, because its photos could not be placed.
- The pull stops once every city that is not paused has 100 rendered photos or is `exhausted`. A paused city counts as done.

## Choices and deviations

- The saved Kyoto search used 20 results per page. Its page 1 is searched again with 30 per page, so results 21 to 30 are not skipped. `next_search_page` stays 1 after the backfill.
- Tokyo's boundary is the Tokyo Metropolis (OSM relation 1543125), which includes the islands, because Tokyo has no separate city boundary in OSM.
- The city-centre point is the Nominatim centre of each city (default for an open question).
- A city whose search runs out of pages, or that stops after 3 pages in a row with no usable photo, is marked `exhausted`, and the pull moves on to the next city. Such a city can end below 100 photos.
- `--dry-run` also lists `cities_that_will_stop`, the cities the next run would stop from the stored pages, and leaves their photos out of `pending_detail_lookups`. It writes nothing.
- Photos with a specific place name but no coordinates wait as `pending` until Nominatim is used. The backfill does not call Nominatim.
- `boundaries` loads 14 city boundaries, and with `--districts` the 58 ward boundaries of Kyoto (11), Osaka (24) and Tokyo (23). The 11 cities added later get city boundaries only, even with `--districts`.

## Open questions, with the defaults used

1. Approximate photos rank alongside exact ones for the city's 100. Default used.
2. If the radius changes later, existing spots are kept. Default used.
3. Until grading exists, first-seen order decides which photos render. Default used.
4. City-centre point source: the Nominatim (OSM) centre of each city. Default used.
5. A city-name-only photo with no coordinates belongs to the city named in its location if that is a target city, otherwise to the searched city. Default used.
6. Shared-point threshold: 2 or more photos at the same point, rounded to 6 decimals.
7. Place-name-only photos: the hourly run looks them up with Nominatim unless `--no-nominatim` is passed.
