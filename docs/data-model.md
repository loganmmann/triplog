# TripLog data model v3.1 and hourly pull

This document describes the schema v3.1 tables and the hourly pull.

## Commands

Run from the repository root.

| Command | What it does | API calls |
| --- | --- | --- |
| `uv run python -m triplog.migrate` | Applies each file in `migrations/` once, in file-name order, and records it in `ops.schema_migrations`. Safe to repeat. | none |
| `uv run python -m triplog.boundaries [--districts] [--from-dir DIR] [--missing-only]` | One-time load of city (and ward) boundaries from OpenStreetMap through Nominatim, at most 1 request per second, cached in `ops.geocode_cache`. `--from-dir` reads saved answers instead. `--missing-only` skips cities whose boundary is already stored, so Kyoto, Osaka and Tokyo are left unchanged. | Nominatim only |
| `uv run python -m triplog.backfill [--data-dir data]` | Imports saved search and detail files, marks SAMPLE rows, copies `data/request_log.json`, validates and assigns spots. Safe to repeat. | none |
| `uv run python -m triplog.hourly [--dry-run] [--max-requests N] [--scheduled] [--no-nominatim]` | One hourly pull. | Unsplash, at most 45 per rolling hour |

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

- `0004_add_eleven_cities.sql` inserts the 11 cities named above, with pull order 4 to 14, the decided order, and the same limits as the first three. Their pull state starts as `paused` and stays paused until Logan's scheduled script starts their pulls. It only inserts rows and does not change Kyoto, Osaka or Tokyo. It is numbered 0004 because 0003 is the photo tags migration. The runner skips migration ids already recorded, so it also works on a database where 0003 is recorded.
- The new cities have no boundary or centre until `boundaries --missing-only` runs.

## Rules used by the pull and the backfill

- Cities are searched in pull order, skipping paused cities. Each is searched by its own name, never "Japan", with 30 results per page. The next page is kept in `ops.city_pull_state`.
- Pending detail lookups run before a new search page. Each new photo gets one lookup. A 404 sets `detail_status = 'not_found'` and is never retried.
- At most 45 Unsplash requests in any rolling hour, counted in `ops.api_requests` across runs. `--max-requests` can only lower this. A run also stops when Unsplash reports 0 requests left, and never retries.
- A lock file (`<database>.pull.lock`) stops overlapping runs. A lock older than 2 hours is treated as left by a crashed run.
- Coordinates decide the city, by point-in-polygon against the city boundaries. Photos outside every city that has a boundary are rejected as `outside_target_cities`.
- A location that is only "Japan", in any language, is rejected as `country_only`. No location at all is `no_location`.
- A point shared by 2 or more photos, or a location that is only the city name, becomes an approximate pin at the city centre.
- Spots use 50 m leader clustering with fixed anchors. Existing assignments are never changed.
- SAMPLE photos (ids starting with SAMPLE, or rows loaded from `data/sample`) are rejected as `sample_data`. They never count toward a target and never render.
- The pull never searches a city that has no boundary, because its photos could not be placed.
- The pull stops once every city that is not paused has 100 rendered photos. A paused city counts as done.

## Choices and deviations

- The saved Kyoto search used 20 results per page. Its page 1 is searched again with 30 per page, so results 21 to 30 are not skipped. `next_search_page` stays 1 after the backfill.
- Tokyo's boundary is the Tokyo Metropolis (OSM relation 1543125), which includes the islands, because Tokyo has no separate city boundary in OSM.
- The city-centre point is the Nominatim centre of each city (default for an open question).
- A city whose search runs out of pages is marked `exhausted`, and the pull moves on to the next city.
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
