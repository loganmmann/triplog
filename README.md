# TripLog

TripLog collects Unsplash photos of Japanese cities, starting with Kyoto, Osaka, and Tokyo, into a local DuckDB database. An hourly pull does the collecting. dbt models the data, and the database uses schema v3.1.

- The pull works through the cities in pull order: Kyoto, then Osaka, then Tokyo, then the cities added later.
- Cities added later stay paused. The pull skips paused cities.
- Each city needs 100 rendered photos, with at most 10 photos per spot. A spot is a cluster of locations within 50 m.
- A city stops early after 3 search pages in a row with no usable photo, so it can end below 100.
- The pull stops once every city that is not paused has 100 rendered photos or has stopped early.
- The map that will show the photos is not built yet.

These files have more detail:

- [docs/decisions.md](docs/decisions.md) records the design decisions.
- [docs/data-model.md](docs/data-model.md) describes the schema, the pull commands, and the pull rules.
- [scheduler/README.md](scheduler/README.md) explains how to run the hourly pull with Windows Task Scheduler.

## Set up

Run every command from the repository root in PowerShell. You need [uv](https://docs.astral.sh/uv/getting-started/installation/), which downloads Python 3.12 if it is missing.

A fresh clone has no database. These commands build it:

```powershell
uv sync
uv run python -m triplog.migrate
uv run python -m triplog.boundaries --districts
uv run python -m triplog.backfill
```

- `migrate` creates the database with schema v3.1, including the photo tag tables.
- `boundaries` downloads the city outlines from OpenStreetMap through Nominatim. With `--districts`, it also downloads the ward outlines. Nominatim is free and needs no key.
- `backfill` imports saved search and detail files from `data/raw`, if there are any. It makes no request.

## Run the hourly pull

To see what the next run would do, start with a dry run. A dry run makes no request and writes nothing. It lists the cities that the next run will stop early under `cities_that_will_stop`.

```powershell
uv run python -m triplog.hourly --dry-run
```

A real run needs your Unsplash key in the environment. The first command prints `True` or `False`, not the key. If it prints `False`, the second command sets the key for this PowerShell window and keeps it out of your command history.

```powershell
Test-Path Env:UNSPLASH_ACCESS_KEY
$env:UNSPLASH_ACCESS_KEY = Read-Host "Unsplash access key"
```

Then run one pull:

```powershell
uv run python -m triplog.hourly
```

The pull accepts these options:

- `--max-requests N` lowers the limit of 50 Unsplash requests in any rolling hour. Anything else that uses the same Unsplash key, such as `triplog fetch`, shares those 50.
- `--no-nominatim` skips the Nominatim lookup of place names.
- `--scheduled` records the run as started by the scheduler.

To run the pull every hour, follow [scheduler/README.md](scheduler/README.md).

## Tag the photos

Run the tag pass after the pulls and before the export. It reads the saved photo details, sets a time of day and subjects on each photo, and makes no API request.

```powershell
uv run python -m triplog.tags
```

Add `--dry-run` to see what would be written without writing it. The pull does not tag photos, so photos from a new pull stay untagged until you run this again. If the command says the database is in use, wait for the hourly pull to finish and run it again.

## Build the map files

Run these two commands in order after the tag pass. If you pass `--db`, give both commands the same database file.

```powershell
uv run python web-shaded/build_city_boundaries.py
uv run python web-shaded/export_shaded_data.py
```

The first command writes `web-shaded/data/city_boundaries.geojson` from the stored city boundaries. The second writes `web-shaded/data/shaded.json` and leaves the boundary file in place. Both open the database read-only and make no request.

If a city has no stored boundary, the first command stops and names the city. Load the missing boundaries first:

```powershell
uv run python -m triplog.boundaries --missing-only
```

This makes one Nominatim request per missing city, and it changes the database. Once a new city's boundary is stored, stored photos that were rejected as outside the target cities move to that city on the next pull.

## Check progress

Run dbt from the repository root, because the database path in `dbt/profiles.yml` is relative. This query shows each city's state and how many rendered photos it has:

```powershell
uv run dbt show --project-dir dbt --profiles-dir dbt --output json --inline "select city_id, state, rendered_photos, counted_photos_needed from {{ ref('city_progress') }} order by pull_order"
```

## Run the tests

```powershell
uv run pytest
uv run dbt run --project-dir dbt --profiles-dir dbt
uv run dbt test --project-dir dbt --profiles-dir dbt
```

Three of the seven dbt models (`stg_unsplash_photos`, `photos_with_location`, and `photos_classified`) belong to the earlier Kyoto pipeline. They read `raw.unsplash_photos`, which exists only after `triplog load` has run. On a database where `triplog load` has never run, those three models fail and the other four build. This command loads the sample data without any API call. The sample photos are fictional and never count toward a city's 100.

```powershell
uv run triplog load --from-file data/sample/SAMPLE_unsplash_search_kyoto.json --details-dir data/sample/photos
```

After the sample load, all seven models build and all 57 dbt tests pass.

## The earlier Kyoto pipeline

Before the hourly pull, TripLog fetched one search of 20 Kyoto photos and loaded it into `raw.unsplash_photos`. These commands still work:

```powershell
uv run triplog fetch
uv run triplog load
uv run triplog report
```

`fetch` needs `UNSPLASH_ACCESS_KEY` and saves its answers under `data/raw`. `load` replaces `raw.unsplash_photos`, which the v3.1 tables do not use. After `dbt run`, this query shows the photo descriptions in full:

```powershell
uv run dbt show --project-dir dbt --profiles-dir dbt --limit 20 --output json --inline "select photo_id, location_status, description, alt_description from {{ ref('photos_classified') }}"
```
