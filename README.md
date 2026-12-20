# TripLog

TripLog pulls one page of Unsplash search results for "Kyoto", and the details of each photo, into a local DuckDB database. dbt then keeps only the photos with real location data.

Run every command from the repository root in PowerShell. You need [uv](https://docs.astral.sh/uv/getting-started/installation/), which downloads Python 3.12 if it is missing.

```powershell
uv sync
```

## Run offline with the sample data

The sample search and the sample details are fictional. These commands make no API call.

```powershell
uv run triplog load --from-file data/sample/SAMPLE_unsplash_search_kyoto.json --details-dir data/sample/photos
uv run dbt run --project-dir dbt --profiles-dir dbt
uv run triplog report
```

The report shows 11 photos pulled, 6 passed, and 5 dropped. `--details-dir` reads the sample details from their own folder, so they never mix with real ones in `data/raw/photos`.

## Run with real Unsplash data

1. Check that your key is set. This command prints `True` or `False`, not the key.

	```powershell
	Test-Path Env:UNSPLASH_ACCESS_KEY
	```

2. If the result is `False`, set the key for this PowerShell window. The prompt keeps the key out of your command history.

	```powershell
	$env:UNSPLASH_ACCESS_KEY = Read-Host "Unsplash access key"
	```

3. Run the pipeline.

	```powershell
	uv run triplog fetch
	uv run triplog load
	uv run dbt run --project-dir dbt --profiles-dir dbt
	uv run triplog report
	```

`fetch` requests only what is not saved yet:

| Request | Saved in | When `fetch` sends it |
| --- | --- | --- |
| One search for 20 photos | `data/raw/unsplash_search_kyoto.json` | The file does not exist, or you pass `--fresh` |
| One detail lookup per photo | `data/raw/photos/<id>.json` | The file does not exist |

If you already have a saved search, `fetch` sends only the detail lookups. If everything is saved, it sends nothing and does not need the key.

To search again, run this command. It also looks up the photos that are new in the results.

```powershell
uv run triplog fetch --fresh
```

### If fetch stops early

`fetch` sends requests back to back, up to 50 in any 60 minutes. A first run needs 21. It stops with exit code 1, and never retries, in these cases:

- You made 50 requests in the past hour. The message says how many seconds to wait.
- Unsplash says that no requests are left this hour.
- Unsplash answers with an error, such as HTTP 403 or 429. Wait an hour after either of those two.
- `data/request_log.json` is damaged. Delete it once an hour has passed since your last request.

The message says how many lookups are left. The responses that arrived are already saved. To get the rest, run `uv run triplog fetch` again without `--fresh`.

## Read the photo descriptions

Some descriptions name a place that the location fields miss. After `dbt run`, this command shows them in full:

```powershell
uv run dbt show --project-dir dbt --profiles-dir dbt --limit 20 --output json --inline "select photo_id, location_status, description, alt_description from {{ ref('photos_classified') }}"
```

## Run the tests

Load a file and run dbt before you run the dbt tests.

```powershell
uv run pytest
uv run dbt test --project-dir dbt --profiles-dir dbt
```

[PROJECT_NOTES.md](PROJECT_NOTES.md) defines the location filter and records the design decisions.
