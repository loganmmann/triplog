# TripLog project notes

## Goal

Find out whether one page of Unsplash search results for "Kyoto" gives enough photos with real location data to place on a map. TripLog is an early local prototype for a travel photography data engineering portfolio.

## Current state

- Logan ran `fetch` against the live API once. It pulled 20 Kyoto photos. None had a `location` key, so the filter kept 0.
- `fetch` now also looks up the details of each photo, which is where Unsplash returns the location. Nobody has run the lookups against the live API yet. The tests use a fake HTTP transport.
- The pipeline works offline with the sample search and the sample details: 11 pulled, 6 passed, 5 dropped.

## Why each photo needs a detail lookup

The search endpoint does not return `location`. [Unsplash's documentation](https://unsplash.com/documentation#search-photos) says: "The photo objects returned here are abbreviated. For full details use GET /photos/:id". Logan's live run confirmed it.

Logan approved one `GET /photos/:id` request per photo on 2026-12-20. A first run makes 21 requests: 1 search and 20 lookups. This replaces the earlier rule of one request per run.

- **`fetch` makes the lookups.** There is no separate command. `fetch` requests whatever is not saved yet, so the same command handles a first run, a search that was saved earlier, and a run that stopped partway.
- **Each detail response is saved unchanged in `data/raw/photos/<id>.json`.** Git ignores the folder. The saved files are the only record of progress. `fetch` writes each one to a temporary file and renames it, so a crash cannot leave half a file.
- **Saved details do not expire.** `--fresh` repeats the search, not the lookups. To look a photo up again, delete its file.
- **A saved detail response decides the location, even when it has none.** The location in the search result counts only for a photo without a saved detail response. The two are never mixed field by field. The detail response is the full record, and the search result is abbreviated.
- **The descriptions come from the search response.** `description` and `alt_description` are in `raw.unsplash_photos` and in every dbt model. The filter does not read them.
- **`detail_file` records where a location came from.** A null means that no lookup is saved. `report` prints how many photos have one and from which folder, so sample details are visible in the output.
- **Photo ids are checked when the search file is read.** An id may have only letters, digits, `_`, and `-`, up to 64 characters. Any other id stops the command before it builds a path or a URL.
- **A detail response must be JSON with the requested id.** Otherwise `fetch` stops and does not save it.
- **A photo that Unsplash has deleted does not block the others.** On HTTP 404, `fetch` prints a warning and goes on. That photo has no saved file, so each later run asks for it again and spends one request.

## Rate limiting

Nothing runs on a schedule. The search and the lookups share one limit.

| Rule | Value | Where it is set |
| --- | --- | --- |
| Most requests in any 60 minutes | 50 | `MAX_REQUESTS_PER_WINDOW` in `src/triplog/request_log.py` |
| Fewest requests left, by `X-Ratelimit-Remaining`, to start another lookup | 1 | `MIN_REQUESTS_REMAINING` in `src/triplog/cli.py` |

The 72-second gap between requests is gone. Logan wants runs to finish as soon as possible, and the gap would have spread 21 requests over at least 24 minutes. Requests now go back to back. The limit of 50 per hour stays.

- **A run that reaches a limit stops and keeps its files.** The message gives the number of saved responses and the number of lookups left, and the exit code is 1. The next `fetch` continues with the missing lookups. `fetch` never waits.
- **`fetch` stops when Unsplash says 0 requests are left.** The old warning below 5 would have fired during normal use. A threshold of 1 lets a run use all 50 requests, and avoids sending one that Unsplash would refuse. A missing or unreadable header does not stop the run.
- **There are no retries.** HTTP 403, HTTP 429, a network failure, and any other error except a 404 on a lookup stop the run.
- **The request log holds only times.** `data/request_log.json` is a list of UTC times from the past hour. It has no key, URL, or header. Git ignores it.
- **`fetch` logs the time before it sends the request.** A failed request still counts. A refused request does not, because it is never sent.
- **A missing log means no recent requests.** This is the normal state before the first request.
- **A damaged log blocks every request.** The recent requests cannot be counted, so `fetch` refuses and tells you when to delete the file. Treating the log as empty would turn the limit off without telling you.
- **A time in the future counts as recent.** It can appear when the computer clock moves back.

The log is per folder. It does not see requests from another copy of the project or another application that uses the same key. It also has no lock, so two `fetch` commands that run at the same time can go over the limit.

## The location filter

A photo has real location data when at least one of these statements is true:

1. It has usable coordinates. Both values are present and in range, and they are not `0,0`.
2. It has a specific place name. Split `location.name` at the commas. At least one part must differ from the city, the country, and every entry in `broad_place_names`.

The comparison ignores case, accents, and surrounding spaces. `broad_place_names` is a variable in `dbt/dbt_project.yml`. It holds names such as "Kyoto" and "Japan", for photos whose city and country fields are empty.

`photos_classified` gives every photo one status:

| `location_status` | Kept | Example |
| --- | --- | --- |
| `coordinates_and_place_name` | Yes | A temple name with coordinates |
| `coordinates_only` | Yes | Coordinates with no name, or with "Kyoto, Japan" |
| `place_name_only` | Yes | "Example Temple, Kyoto, Japan" without coordinates |
| `city_or_country_only` | No | "Kyoto, Japan" |
| `no_location` | No | The location is missing, null, or blank |

Known limits:

- Coordinates always pass, as the requirements ask. A photo tagged "Kyoto, Japan" may carry the coordinates of the city center, so check the `coordinates_only` count before you trust the pins.
- A district such as "Example Ward, Kyoto, Japan" passes, because it is more specific than the city.
- "Osaka, Japan" passes if Unsplash leaves the city and country fields empty, because "osaka" is not in `broad_place_names`.
- The filter does not check that a photo is in Kyoto. Two of Logan's 20 results show the Chureito Pagoda near Mount Fuji, and they pass if their location is filled in.
- Unsplash can return place names in another language. A real detail response had the country "Japon" and the name part "Préfecture de Gunma". The country field covers "Japon", but a name such as "Préfecture de Kyoto, Japon" would pass as a specific place.

## Decisions

- **The project is named TripLog.** On 2026-12-20 it was renamed from `photo-map-spike`, and its folder moved to `/workspace/triplog`. The Python package, the command, the dbt project, and the dbt profile are all named `triplog`. The database file is `data/triplog.duckdb`. The old command and package names no longer work.
- **Each load replaces the raw table.** The table always matches one file, so a second load cannot create duplicates, and sample rows never mix with live rows. The replacement is one transaction, so a failed load keeps the old rows.
- **The dbt models are views.** The report always reflects the last load, even if you skip `dbt run` after the first time.
- **`httpx` makes the request.** By default it does not retry. Redirects are off, so the key goes only to `api.unsplash.com`.
- **Errors show the status or the error type, and nothing else.** The HTTP library can quote a malformed header in its error text, and the header contains the key.
- **The raw JSON is saved unchanged.** You can reload it without another request. Git ignores it.
- **The database path in `dbt/profiles.yml` is relative.** It resolves from the folder where you run dbt, so run dbt from the repository root.
- **dbt stays on version 1.** dbt prints a notice that version 2 is available. `uv.lock` pins the versions that were tested.

## Next steps

1. On Logan's PC, run `fetch`, `load`, `dbt run`, and `report`. The saved search is reused, so `fetch` makes 20 requests.
2. Read the report. If few photos pass, use the descriptions to decide whether a place name in the text should count, or whether to use another source, such as Logan's own photos with GPS EXIF data.
3. If broad names in other languages pass the filter, add them to `broad_place_names`.
4. Before you publish a map, read the Unsplash API guidelines on attribution and image links.
