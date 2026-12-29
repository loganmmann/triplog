"""The hourly pull: the cities in pull order, skipping paused ones, at most 50 Unsplash requests per rolling hour.

A city stops after 3 search pages in a row with no usable photo. When only the rolling-hour count is at
its limit, the run waits up to 10 minutes in total for the next request to free up.

    uv run python -m triplog.hourly                 # one run
    uv run python -m triplog.hourly --dry-run       # show the plan; no request, no write
    uv run python -m triplog.hourly --max-requests 10

The Unsplash key is read from UNSPLASH_ACCESS_KEY and never printed or logged.
"""

import argparse
import json
import os
import sys
import time
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx

from triplog.boundaries import Nominatim, cached, normalize, store_cache, store_raw
from triplog.db import DEFAULT_DATABASE, connect, table_exists
from triplog.ingest import (
    append_response,
    mark_not_found,
    record_discovery,
    upsert_detail,
    upsert_discovered,
)
from triplog.loader import SAFE_PHOTO_ID
from triplog.spots import assign_spots
from triplog.validate import validate_all

API_URL = "https://api.unsplash.com"
MAX_REQUESTS_PER_HOUR = 50
MAX_EMPTY_PAGES_IN_A_ROW = 3
MAX_WAIT_SECONDS = 600
WAIT_MARGIN_SECONDS = 0.1
PER_PAGE = 30
LOCK_STALE_AFTER = timedelta(hours=2)


class AlreadyRunning(Exception):
    pass


@contextmanager
def run_lock(database: Path):
    """A lock file created exclusively, so two runs cannot overlap. A lock older than
    2 hours is treated as left by a crashed run and replaced."""
    lock = Path(str(database) + ".pull.lock")
    lock.parent.mkdir(parents=True, exist_ok=True)
    try:
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        age = time.time() - lock.stat().st_mtime
        if age < LOCK_STALE_AFTER.total_seconds():
            raise AlreadyRunning(f"Another pull holds {lock.as_posix()}.") from None
        lock.unlink(missing_ok=True)
        try:
            fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            raise AlreadyRunning(f"Another pull holds {lock.as_posix()}.") from None
    try:
        os.write(fd, str(os.getpid()).encode())
        os.close(fd)
        yield
    finally:
        lock.unlink(missing_ok=True)


def requests_last_hour(connection, now: datetime | None = None) -> int:
    now = now or datetime.now(UTC)
    return connection.execute(
        """select count(*) from ops.api_requests
           where service = 'unsplash' and (requested_at > ?::timestamptz - interval 1 hour or requested_at > ?::timestamptz)""",
        [now, now],
    ).fetchone()[0]


class Budget:
    def __init__(self, connection, run_id: int, limit: int):
        self.connection, self.run_id, self.limit = connection, run_id, limit
        self.used_this_run = 0
        self.remaining_header: int | None = None
        self.stop_reason: str | None = None
        self.waited = 0.0

    def wait_for_slot(self) -> bool:
        """Sleep until enough requests leave the rolling hour to free one, if that fits in the wait left.

        Scheduled runs start exactly 1 hour apart, so the previous run's last requests are still inside
        the hour for a few seconds or minutes. Stopping then would waste the whole run. Only the ledger
        is waited for: a stop reason or an Unsplash header of 0 means more waiting would not help."""
        if self.stop_reason or self.limit <= 0 or (self.remaining_header is not None and self.remaining_header <= 0):
            return False
        frees_at = self.connection.execute(
            """select epoch(requested_at) from ops.api_requests where service = 'unsplash'
               order by requested_at desc limit 1 offset ?""", [self.limit - 1],
        ).fetchone()
        if frees_at is None:
            return False
        seconds = max(frees_at[0] + 3600 - time.time() + WAIT_MARGIN_SECONDS, 0)
        if seconds > MAX_WAIT_SECONDS - self.waited:
            return False
        time.sleep(seconds)
        self.waited += seconds
        return True

    def available(self) -> int:
        if self.stop_reason:
            return 0
        left = self.limit - requests_last_hour(self.connection)
        if self.remaining_header is not None:
            left = min(left, self.remaining_header)
        return max(left, 0)

    def record(self, endpoint: str, photo_id=None, city_id=None, page=None) -> int:
        """Written before the request is sent, so a failed request still counts."""
        self.used_this_run += 1
        return self.connection.execute(
            """insert into ops.api_requests (run_id, service, endpoint, photo_id, city_id, search_page)
               values (?, 'unsplash', ?, ?, ?, ?) returning request_id""",
            [self.run_id, endpoint, photo_id, city_id, page],
        ).fetchone()[0]

    def finish(self, request_id: int, status: int | None, outcome: str, headers=None, response_id=None) -> None:
        limit = remaining = None
        if headers is not None:
            limit = int(headers.get("X-Ratelimit-Limit", "")) if headers.get("X-Ratelimit-Limit", "").isdecimal() else None
            text = headers.get("X-Ratelimit-Remaining", "")
            remaining = int(text) if text.isdecimal() else None
            if remaining is not None:
                self.remaining_header = remaining
        self.connection.execute(
            """update ops.api_requests set http_status = ?, outcome = ?, ratelimit_limit = ?, ratelimit_remaining = ?,
                   response_id = ? where request_id = ?""",
            [status, outcome, limit, remaining, response_id, request_id],
        )


class PlaceGeocoder:
    """Nominatim forward geocoding for place names, cached, at most 1 request per second."""

    def __init__(self, transport=None, max_requests: int = 20):
        self.nominatim = Nominatim(transport)
        self.max_requests = max_requests

    def lookup(self, connection, name: str):
        key = normalize(name)
        row = connection.execute(
            "select geocode_id, found, latitude, longitude, osm_class, osm_place_type from ops.geocode_cache "
            "where query_kind = 'place_name' and query_normalized = ?", [key]
        ).fetchone()
        if row is None:
            if self.nominatim.requests >= self.max_requests:
                return None
            params = {"q": name, "format": "jsonv2", "limit": 5, "addressdetails": 1, "countrycodes": "jp"}
            status, results = self.nominatim.search(params)
            response_id = store_raw(connection, "nominatim_search", params, status, results, None)
            store_cache(connection, "place_name", key, name, params, results, response_id)
            connection.execute(
                "insert into ops.api_requests (service, endpoint, http_status, outcome, response_id) "
                "values ('nominatim', 'nominatim_search', ?, 'ok', ?)", [status, response_id]
            )
            row = connection.execute(
                "select geocode_id, found, latitude, longitude, osm_class, osm_place_type from ops.geocode_cache "
                "where query_kind = 'place_name' and query_normalized = ?", [key]
            ).fetchone()
        return dict(zip(["geocode_id", "found", "latitude", "longitude", "osm_class", "osm_place_type"], row))

    def close(self):
        self.nominatim.client.close()


def read_key() -> str:
    key = os.environ.get("UNSPLASH_ACCESS_KEY", "").strip()
    if not key:
        raise SystemExit("UNSPLASH_ACCESS_KEY is not set. No request was made.")
    if not (key.isascii() and key.isprintable()):
        raise SystemExit("UNSPLASH_ACCESS_KEY has characters that a header cannot carry. No request was made.")
    return key


def cities_in_order(connection):
    return connection.execute(
        """select c.city_id, c.search_query, s.next_search_page, s.state, p.target_met, s.search_total_pages
           from core.cities c join ops.city_pull_state s using (city_id) join ops.city_progress p using (city_id)
           order by c.pull_order"""
    ).fetchall()


def cities_with_boundary(connection) -> set[str]:
    return {r[0] for r in connection.execute("select city_id from core.cities where boundary is not null").fetchall()}


def current_city(connection, with_boundary: set[str], skip=()):
    return next(
        (row for row in cities_in_order(connection)
         if not row[4] and row[3] not in ("exhausted", "paused") and row[0] in with_boundary and row[0] not in skip),
        None,
    )


def empty_pages_in_a_row(connection, city_id: str) -> int:
    """Search pages newest first. A usable page resets the count. A page whose photos are still
    pending (detail or place name not settled) is not empty and restarts the run of empty pages."""
    pages = connection.execute(
        """select bool_or(p.validation_status = 'usable' and p.assigned_city_id = d.city_id),
                  bool_or(p.validation_status = 'pending')
           from core.photo_discoveries d join core.photos p using (photo_id)
           where d.city_id = ? group by d.search_page order by d.search_page desc""",
        [city_id],
    ).fetchall()
    empty = 0
    for usable, open_ in pages:
        if usable:
            break
        empty = 0 if open_ else empty + 1
        if empty >= MAX_EMPTY_PAGES_IN_A_ROW:
            break
    return empty


def stalled_cities(connection, with_boundary: set[str]) -> list[str]:
    """The cities the loop would stop now: the current one, then the next, and so on. Writes nothing."""
    stopped: list[str] = []
    while (city := current_city(connection, with_boundary, stopped)) and \
            empty_pages_in_a_row(connection, city[0]) >= MAX_EMPTY_PAGES_IN_A_ROW:
        stopped.append(city[0])
    return stopped


def pending_details(connection, stopping=()) -> list[str]:
    """Photos found only by exhausted cities (or cities in `stopping`) stay pending and are not looked up."""
    return [
        r[0] for r in connection.execute(
            """select p.photo_id from core.photos p
               where p.detail_status = 'pending' and not starts_with(upper(p.photo_id), 'SAMPLE')
                 and (not exists (select 1 from core.photo_discoveries d where d.photo_id = p.photo_id)
                      or exists (select 1 from core.photo_discoveries d
                                 left join ops.city_pull_state s on s.city_id = d.city_id
                                 where d.photo_id = p.photo_id
                                   and coalesce(s.state, '') <> 'exhausted'
                                   and not list_contains(?::varchar[], d.city_id)))
               order by p.first_seen_at, p.photo_id""",
            [list(stopping)],
        ).fetchall()
    ]


def all_done(connection) -> bool:
    return all(row[4] or row[3] in ("exhausted", "paused") for row in cities_in_order(connection))


def dry_run(database: Path, limit: int) -> dict:
    with connect(database, read_only=True) as connection:
        used = requests_last_hour(connection)
        stopping = stalled_cities(connection, cities_with_boundary(connection))
        plan = {
            "dry_run": True,
            "unsplash_requests_last_hour": used,
            "requests_allowed_now": max(limit - used, 0),
            "limit": limit,
            "pending_detail_lookups": len(pending_details(connection, stopping)),
            "cities_that_will_stop": stopping,
            "cities": [
                dict(zip(["city", "query", "next_page", "state", "target_met", "total_pages"], row))
                for row in cities_in_order(connection)
            ],
            "all_cities_done": all_done(connection),
            "boundaries_loaded": connection.execute(
                "select count(*) from core.cities where boundary is not null").fetchone()[0],
        }
    return plan


def pull(
    database: Path = DEFAULT_DATABASE,
    *,
    max_requests: int | None = None,
    trigger: str = "manual",
    transport: httpx.BaseTransport | None = None,
    nominatim_transport: httpx.BaseTransport | None = None,
    use_nominatim: bool = True,
    access_key: str | None = None,
) -> dict:
    limit = MAX_REQUESTS_PER_HOUR if max_requests is None else max_requests
    if not 0 <= limit <= MAX_REQUESTS_PER_HOUR:
        raise ValueError(f"--max-requests must be between 0 and {MAX_REQUESTS_PER_HOUR}.")
    with run_lock(database):
        return _pull_locked(database, limit, trigger, transport, nominatim_transport, use_nominatim, access_key)


def _pull_locked(database, limit, trigger, transport, nominatim_transport, use_nominatim, access_key):
    summary = {"requests": 0, "search_pages": 0, "details_saved": 0, "not_found": 0, "new_photos": 0, "duplicates": 0,
               "stalled_cities": []}
    with connect(database) as connection:
        if not table_exists(connection, "ops", "schema_migrations"):
            raise SystemExit("The database is not migrated. Run 'uv run python -m triplog.migrate' first.")
        run_id = connection.execute(
            "insert into ops.pull_runs (trigger, scheduler, request_budget) values (?, ?, ?) returning run_id",
            [trigger, "windows_task_scheduler" if trigger == "schedule" else None, limit],
        ).fetchone()[0]
        status, error = "finished", None
        budget = Budget(connection, run_id, limit)
        client = None
        geocoder = PlaceGeocoder(nominatim_transport) if use_nominatim else None
        try:
            if all_done(connection):
                status = "nothing_to_do"
            else:
                if budget.available() > 0 or pending_details(connection):
                    pass
                key = access_key or read_key()
                client = httpx.Client(
                    base_url=API_URL,
                    headers={"Authorization": f"Client-ID {key}", "Accept-Version": "v1"},
                    transport=transport, timeout=30, follow_redirects=False,
                )
                status = _work(connection, client, budget, run_id, summary, geocoder)
            # Validation, spots and progress run even when no request was possible.
            summary["validation"] = validate_all(connection, geocoder)
            summary["locations_clustered"] = assign_spots(connection, run_id)
            from triplog.backfill import refresh_city_state
            refresh_city_state(connection)
            if status == "finished" and all_done(connection):
                summary["all_cities_done"] = True
        except SystemExit as stop:
            status, error = "stopped_error", str(stop)
        except Exception as failure:  # never include request headers in messages
            status, error = "stopped_error", f"{type(failure).__name__}: {failure}"[:500]
        finally:
            if client is not None:
                client.close()
            if geocoder is not None:
                geocoder.close()
            summary["requests"] = budget.used_this_run
            summary["waited_seconds"] = round(budget.waited)
            connection.execute(
                """update ops.pull_runs set finished_at = now(), status = ?, error_message = ?,
                       unsplash_requests = ?, search_pages = ?, details_saved = ?, new_photos = ?,
                       duplicate_photos = ? where run_id = ?""",
                [status, error, budget.used_this_run, summary["search_pages"], summary["details_saved"],
                 summary["new_photos"], summary["duplicates"], run_id],
            )
        summary.update(run_id=run_id, status=status, error=error)
        summary["progress"] = connection.execute(
            "select city_id, rendered_photos, target_usable_photos, state, next_search_page from ops.city_progress order by pull_order"
        ).fetchall()
    return summary


def _get(client, budget, path, params, endpoint, photo_id=None, city_id=None, page=None):
    request_id = budget.record(endpoint, photo_id, city_id, page)
    try:
        response = client.get(path, params=params)
    except httpx.HTTPError as failure:
        budget.finish(request_id, None, "network_error")
        budget.stop_reason = f"network error: {type(failure).__name__}"
        return None, request_id
    return response, request_id


def _work(connection, client, budget, run_id, summary, geocoder) -> str:
    """Order: stop a stalled current city, then pending detail lookups, then the next search page."""
    with_boundary = cities_with_boundary(connection)
    while True:
        if all_done(connection):
            return "finished"
        current = current_city(connection, with_boundary)
        if current and empty_pages_in_a_row(connection, current[0]) >= MAX_EMPTY_PAGES_IN_A_ROW:
            connection.execute(
                "update ops.city_pull_state set state = 'exhausted', updated_at = now() where city_id = ?", [current[0]]
            )
            summary["stalled_cities"].append(current[0])
            continue
        while budget.available() <= 0:
            if not budget.wait_for_slot():
                return "stopped_rate_limit" if budget.stop_reason is None else "stopped_error"

        pending = pending_details(connection)
        if pending:
            outcome = _lookup(connection, client, budget, run_id, summary, pending[0])
            if outcome == "stop":
                return "stopped_rate_limit" if "rate" in (budget.stop_reason or "") else "stopped_error"
            # Validate during the pull so a city that reaches 100 stops costing requests.
            validate_all(connection, geocoder)
            assign_spots(connection, run_id)
            from triplog.backfill import refresh_city_state
            refresh_city_state(connection)
            continue

        if current is None:
            return "finished"
        city_id, query, page, _, _, total_pages = current
        if query.strip().lower() == "japan":
            raise RuntimeError("Refusing to search for 'Japan'.")
        if total_pages is not None and page > total_pages:
            connection.execute("update ops.city_pull_state set state = 'exhausted' where city_id = ?", [city_id])
            continue
        response, request_id = _get(
            client, budget, "/search/photos", {"query": query, "page": page, "per_page": PER_PAGE},
            "search_photos", city_id=city_id, page=page,
        )
        if response is None:
            return "stopped_error"
        if response.status_code != 200:
            outcome = "rate_limited" if response.status_code in (403, 429) else "http_error"
            budget.finish(request_id, response.status_code, outcome, response.headers)
            budget.stop_reason = f"HTTP {response.status_code}" + (" rate limit" if outcome == "rate_limited" else "")
            return "stopped_rate_limit" if outcome == "rate_limited" else "stopped_error"
        try:
            payload = response.json()
            results = payload["results"]
            assert isinstance(results, list)
        except Exception:
            budget.finish(request_id, 200, "http_error", response.headers)
            budget.stop_reason = "search response was not valid"
            return "stopped_error"
        response_id = append_response(
            connection, "search_photos", payload, run_id=run_id, city_id=city_id,
            params={"query": query, "page": page, "per_page": PER_PAGE},
        )
        budget.finish(request_id, 200, "ok", response.headers, response_id)
        summary["search_pages"] += 1
        for position, photo in enumerate(results, start=1):
            pid = photo.get("id") if isinstance(photo, dict) else None
            if not isinstance(pid, str) or not SAFE_PHOTO_ID.fullmatch(pid):
                continue
            if upsert_discovered(connection, photo, run_id):
                summary["new_photos"] += 1
            else:
                summary["duplicates"] += 1
            record_discovery(connection, pid, city_id, page, position, run_id)
        connection.execute(
            """update ops.city_pull_state set next_search_page = ?, pages_fetched = pages_fetched + 1,
                   search_total_pages = coalesce(?, search_total_pages), state = 'active',
                   last_new_photo_at = case when ? > 0 then now() else last_new_photo_at end, updated_at = now()
               where city_id = ?""",
            [page + 1, payload.get("total_pages"), len(results), city_id],
        )
        if not results:
            connection.execute("update ops.city_pull_state set state = 'exhausted' where city_id = ?", [city_id])


def _lookup(connection, client, budget, run_id, summary, photo_id: str) -> str:
    response, request_id = _get(client, budget, f"/photos/{photo_id}", None, "photo_detail", photo_id=photo_id)
    if response is None:
        return "stop"
    if response.status_code == 404:
        response_id = None
        try:
            response_id = append_response(
                connection, "photo_detail", response.json(), run_id=run_id, photo_id=photo_id,
                params={"photo_id": photo_id}, http_status=404,
            )
        except ValueError:
            pass
        budget.finish(request_id, 404, "not_found", response.headers, response_id)
        mark_not_found(connection, photo_id)
        summary["not_found"] += 1
        return "ok"
    if response.status_code != 200:
        outcome = "rate_limited" if response.status_code in (403, 429) else "http_error"
        budget.finish(request_id, response.status_code, outcome, response.headers)
        budget.stop_reason = f"HTTP {response.status_code}" + (" rate limit" if outcome == "rate_limited" else "")
        connection.execute(
            "update core.photos set detail_attempts = detail_attempts + 1 where photo_id = ?", [photo_id]
        )
        return "stop"
    try:
        photo = response.json()
        assert isinstance(photo, dict) and photo.get("id") == photo_id
    except Exception:
        budget.finish(request_id, 200, "http_error", response.headers)
        budget.stop_reason = "detail response was not valid"
        return "stop"
    response_id = append_response(
        connection, "photo_detail", photo, run_id=run_id, photo_id=photo_id, params={"photo_id": photo_id}
    )
    budget.finish(request_id, 200, "ok", response.headers, response_id)
    upsert_detail(connection, photo, response_id, run_id)
    summary["details_saved"] += 1
    return "ok"


def main(argv=None):
    parser = argparse.ArgumentParser(prog="triplog-hourly", description="one hourly pull of Unsplash photos")
    parser.add_argument("--database", type=Path, default=DEFAULT_DATABASE)
    parser.add_argument("--dry-run", action="store_true", help="show the plan; make no request and write nothing")
    parser.add_argument("--max-requests", type=int, default=None, help=f"lower the limit of {MAX_REQUESTS_PER_HOUR}")
    parser.add_argument("--scheduled", action="store_true", help="record the run as started by the scheduler")
    parser.add_argument("--no-nominatim", action="store_true", help="do not look up place names with Nominatim")
    arguments = parser.parse_args(argv)
    limit = MAX_REQUESTS_PER_HOUR if arguments.max_requests is None else arguments.max_requests
    if not 0 <= limit <= MAX_REQUESTS_PER_HOUR:
        sys.exit(f"--max-requests must be between 0 and {MAX_REQUESTS_PER_HOUR}.")
    if arguments.dry_run:
        print(json.dumps(dry_run(arguments.database, limit), indent=2, default=str))
        return
    try:
        summary = pull(
            arguments.database, max_requests=limit, trigger="schedule" if arguments.scheduled else "manual",
            use_nominatim=not arguments.no_nominatim,
        )
    except AlreadyRunning as busy:
        print(f"Skipped: {busy}")
        return
    print(json.dumps(summary, indent=2, default=str))
    if summary["status"] == "stopped_error":
        sys.exit(1)


if __name__ == "__main__":
    main()
