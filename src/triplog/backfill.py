"""Import saved Unsplash files into the v3.1 tables. Makes no API request.

    uv run python -m triplog.backfill --data-dir data

Reads <data-dir>/raw/unsplash_search_*.json and <data-dir>/raw/photos/*.json, appends each
file once to raw.api_responses, upserts core.photos, copies data/request_log.json into
ops.api_requests, and marks SAMPLE rows in the legacy raw.unsplash_photos as sample_data.
Then it validates and assigns spots. Running it again changes nothing.
"""

import argparse
import json
import re
import sys
from datetime import UTC, datetime
from pathlib import Path

from triplog.db import DEFAULT_DATABASE, connect, table_exists
from triplog.ingest import (
    append_response,
    mark_not_found,
    record_discovery,
    upsert_detail,
    upsert_discovered,
)
from triplog.migrate import migrate
from triplog.places import is_sample_id
from triplog.spots import assign_spots
from triplog.validate import validate_all

SEARCH_FILE = re.compile(r"unsplash_search_([a-z]+)\.json")
SAFE_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")


def file_time(path: Path) -> datetime:
    return datetime.fromtimestamp(path.stat().st_mtime, UTC)


def import_saved_files(connection, data_dir: Path, run_id: int | None = None) -> dict:
    stats = {"search_files": 0, "detail_files": 0, "responses_appended": 0, "photos_new": 0, "sample_files_skipped": 0}
    raw = data_dir / "raw"
    cities = {r[0] for r in connection.execute("select city_id from core.cities").fetchall()}
    for path in sorted(raw.glob("unsplash_search_*.json")):
        match = SEARCH_FILE.fullmatch(path.name)
        city_id = match.group(1) if match else None
        if city_id not in cities:
            continue
        payload = json.loads(path.read_text(encoding="utf-8"))
        results = payload.get("results") or []
        stats["search_files"] += 1
        seen = file_time(path)
        response_id = append_response(
            connection, "search_photos", payload, run_id=run_id, city_id=city_id,
            params={"query": city_id.capitalize(), "page": 1, "imported": True},
            source_file=path.as_posix(), fetched_at=seen, skip_if_imported=True,
        )
        stats["responses_appended"] += response_id is not None
        for position, photo in enumerate(results, start=1):
            pid = photo.get("id")
            if not isinstance(pid, str) or not SAFE_ID.fullmatch(pid):
                continue
            if is_sample_id(pid):
                stats["sample_files_skipped"] += 1
                continue
            stats["photos_new"] += upsert_discovered(connection, photo, run_id, seen)
            record_discovery(connection, pid, city_id, 1, position, run_id, seen)
        # The saved search used per_page 20, so page 1 is searched again with 30 per page
        # rather than skipping results 21-30. next_search_page stays at 1.
        connection.execute(
            "update ops.city_pull_state set search_total_pages = coalesce(search_total_pages, ?) where city_id = ?",
            [payload.get("total_pages"), city_id],
        )

    for path in sorted((raw / "photos").glob("*.json")):
        photo = json.loads(path.read_text(encoding="utf-8"))
        pid = photo.get("id") if isinstance(photo, dict) else None
        if not isinstance(pid, str) or not SAFE_ID.fullmatch(pid) or path.stem != pid:
            continue
        if is_sample_id(pid):
            stats["sample_files_skipped"] += 1
            continue
        stats["detail_files"] += 1
        seen = file_time(path)
        response_id = append_response(
            connection, "photo_detail", photo, run_id=run_id, photo_id=pid, params={"photo_id": pid},
            source_file=path.as_posix(), fetched_at=seen, skip_if_imported=True,
        )
        if response_id is None:
            response_id = connection.execute(
                "select response_id from raw.api_responses where source_file = ? and endpoint = 'photo_detail' order by response_id limit 1",
                [path.as_posix()],
            ).fetchone()[0]
            already = connection.execute(
                "select detail_status from core.photos where photo_id = ?", [pid]
            ).fetchone()
            if already and already[0] == "saved":
                continue
        else:
            stats["responses_appended"] += 1
        upsert_detail(connection, photo, response_id, run_id, seen)
    return stats


def mark_legacy_samples(connection) -> int:
    """SAMPLE rows in the legacy table become rejected sample_data rows in core.photos."""
    if not table_exists(connection, "raw", "unsplash_photos"):
        return 0
    rows = connection.execute(
        """select photo_id, description, alt_description from raw.unsplash_photos
           where starts_with(upper(photo_id), 'SAMPLE') or source_file like '%sample%'"""
    ).fetchall()
    for pid, description, alt in rows:
        connection.execute(
            """insert into core.photos (photo_id, description, alt_description, validation_status, rejection_reason, detail_status)
               values (?, ?, ?, 'rejected', 'sample_data', 'legacy_missing')
               on conflict (photo_id) do update set validation_status = 'rejected', rejection_reason = 'sample_data',
                   assigned_city_id = null, city_assignment_method = null, location_id = null""",
            [pid, description, alt],
        )
    return len(rows)


def import_request_log(connection, data_dir: Path) -> int:
    """Copy the old request times so requests made before the switch still count for an hour."""
    log = data_dir / "request_log.json"
    if not log.is_file():
        return 0
    if connection.execute(
        "select count(*) from ops.api_requests where endpoint = 'legacy_request_log'"
    ).fetchone()[0]:
        return 0
    times = json.loads(log.read_text(encoding="utf-8"))
    for text in times:
        connection.execute(
            """insert into ops.api_requests (service, endpoint, requested_at, outcome)
               values ('unsplash', 'legacy_request_log', ?, 'ok')""",
            [datetime.fromisoformat(text)],
        )
    return len(times)


def refresh_city_state(connection) -> None:
    connection.execute(
        """update ops.city_pull_state s set
               usable_photos_stored = p.usable_photos_stored,
               counted_photos = p.rendered_photos,
               state = case when p.target_met then 'target_met'
                            when s.state = 'target_met' then 'active'
                            else s.state end,
               updated_at = now()
           from ops.city_progress p where p.city_id = s.city_id"""
    )


def backfill(database: Path, data_dir: Path, geocoder=None) -> dict:
    migrate(database)
    with connect(database) as connection:
        connection.execute("begin")
        try:
            run_id = connection.execute(
                "insert into ops.pull_runs (trigger, status) values ('migration', 'running') returning run_id"
            ).fetchone()[0]
            report = import_saved_files(connection, data_dir, run_id)
            report["legacy_sample_rows"] = mark_legacy_samples(connection)
            report["request_log_imported"] = import_request_log(connection, data_dir)
            report["validation"] = validate_all(connection, geocoder)
            report["locations_clustered"] = assign_spots(connection, run_id)
            refresh_city_state(connection)
            connection.execute(
                "update ops.pull_runs set status = 'finished', finished_at = now() where run_id = ?", [run_id]
            )
            connection.execute("commit")
        except Exception:
            connection.execute("rollback")
            raise
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(prog="triplog-backfill", description="import saved Unsplash files (no API calls)")
    parser.add_argument("--database", type=Path, default=DEFAULT_DATABASE)
    parser.add_argument("--data-dir", type=Path, default=Path("data"))
    arguments = parser.parse_args(argv)
    print(json.dumps(backfill(arguments.database, arguments.data_dir), indent=2, default=str))


if __name__ == "__main__":
    sys.exit(main())
