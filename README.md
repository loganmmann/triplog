# TripLog

TripLog maps where travel photos of Japan were taken. It collects geotagged Unsplash photos of 14 Japanese cities, checks and models them with DuckDB and dbt, and shows them on a shaded city map. TripLog is one project on [loganmann.com](https://loganmann.com).

## What it does

- **City map.** Each of the 14 cities is shaded by its real city boundary, and the map holds about 1,300 photos. You can filter photos by time of day (daylight, golden hour, night) and by subject.
- **Hourly pull.** A job pulls photos from the Unsplash API within its limit of 50 requests an hour. It keeps only photos with a real location inside a target city, and it allows at most 10 photos per spot so that one landmark can't fill a city.
- **Modeling.** A Python pass tags each photo with a time of day and subjects. dbt models stage the raw responses, track each city's progress, and build the map's photo table. An export step writes the map's data file.

## Tech stack

- Python 3.12, managed with uv
- DuckDB with the spatial extension, and dbt (dbt-duckdb)
- City boundaries from OpenStreetMap through Nominatim
- A static front end with MapLibre GL and VersaTiles map tiles
- pytest and dbt tests

The planned cloud version runs the hourly pull on AWS Lambda, stores raw data in S3, runs the dbt models on Databricks, and serves the map from S3 through CloudFront. See [docs/design/cloud-pipeline.md](docs/design/cloud-pipeline.md).

## Run it locally

You need [uv](https://docs.astral.sh/uv/getting-started/installation/). Run these commands from the repository root:

```powershell
uv sync
uv run python -m triplog.migrate
uv run python -m triplog.boundaries --districts
uv run python web-shaded/build_city_boundaries.py
uv run python web-shaded/export_shaded_data.py
```

- `build_city_boundaries.py` writes `web-shaded/data/city_boundaries.geojson`, and `export_shaded_data.py` writes `web-shaded/data/shaded.json`. The map needs both files.
- A fresh clone has no photos yet, so the map shows the 14 shaded cities with no photos until the hourly pull and the tag pass have run.

To view the map, serve the `web-shaded` folder and open http://localhost:8000/:

```powershell
cd web-shaded
python -m http.server 8000
```

[docs/running.md](docs/running.md) covers the hourly pull, the tag pass, the map export, and the tests.

## Repository layout

- `src/triplog/`: the pull, tagging, and database code
- `dbt/`: the dbt models and tests
- `migrations/`: the database schema
- `web-shaded/`: the map
- `docs/`: design decisions, the data model, and the cloud design
