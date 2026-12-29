import argparse
import os
import sys
from datetime import UTC, datetime
from pathlib import Path

import duckdb
import httpx

from triplog.loader import (
    ResponseFormatError,
    detail_path,
    parse_detail,
    read_details,
    read_search_response,
    replace_photos,
)
from triplog.report import build_report
from triplog.request_log import RequestRefused, record_request
from triplog.unsplash import PhotoNotFound, UnsplashError, get_photo, open_client, search_photos

RAW_FILE = Path("data/raw/unsplash_search_kyoto.json")
DETAILS_DIR = Path("data/raw/photos")
REQUEST_LOG = Path("data/request_log.json")
DATABASE = Path("data/triplog.duckdb")
MIN_REQUESTS_REMAINING = 1


def read_access_key() -> str:
    access_key = os.environ.get("UNSPLASH_ACCESS_KEY", "").strip()
    if not access_key:
        sys.exit("UNSPLASH_ACCESS_KEY is not set. No request was made.")
    # HTTP libraries can quote an invalid header value in their error text.
    if not (access_key.isascii() and access_key.isprintable()):
        sys.exit("UNSPLASH_ACCESS_KEY has characters that a header cannot carry. No request was made.")
    return access_key


def fetch(fresh: bool, transport: httpx.BaseTransport | None = None) -> None:
    """Make only the requests whose responses are not saved yet: the search, then photo details."""
    needs_search = fresh or not RAW_FILE.is_file()
    if not needs_search:
        print(f"Reused {RAW_FILE.as_posix()}. Pass --fresh to search again.")
        if not photos_without_details():
            print("Every photo already has a saved detail response. No request was made.")
            return

    with open_client(read_access_key(), transport) as client:
        remaining = fetch_search(client) if needs_search else None
        fetch_details(client, photos_without_details(), remaining)


def photos_without_details() -> list[str]:
    try:
        photos = read_search_response(RAW_FILE)
    except ResponseFormatError as error:
        sys.exit(f"{error} Run 'triplog fetch --fresh' to replace it.")
    photo_ids = dict.fromkeys(photo["id"] for photo in photos)
    return [photo_id for photo_id in photo_ids if not detail_path(DETAILS_DIR, photo_id).is_file()]


def fetch_search(client: httpx.Client) -> int | None:
    """Save a new search response and return the requests that Unsplash says are left."""
    try:
        record_request(REQUEST_LOG, datetime.now(UTC))
        response = search_photos(client, query="Kyoto", per_page=20)
    except RequestRefused as refusal:
        sys.exit(f"{refusal} No request was made.")
    except UnsplashError as error:
        sys.exit(str(error))
    save_response(RAW_FILE, response.body)
    print(f"Saved {RAW_FILE.as_posix()}")
    return response.requests_remaining


def fetch_details(client: httpx.Client, photo_ids: list[str], remaining: int | None) -> None:
    """Save one detail response per photo, and exit with the number left if a limit stops the run."""
    saved = 0
    for position, photo_id in enumerate(photo_ids):
        try:
            if remaining is not None and remaining < MIN_REQUESTS_REMAINING:
                raise RequestRefused(
                    f"Unsplash says that {remaining} requests are left this hour. Wait up to an hour."
                )
            record_request(REQUEST_LOG, datetime.now(UTC))
            response = get_photo(client, photo_id)
            parse_detail(response.body, photo_id)
        except PhotoNotFound:
            print(f"WARNING: Unsplash no longer has photo {photo_id}. Skipped it.", file=sys.stderr)
            continue
        except (RequestRefused, UnsplashError, ResponseFormatError) as error:
            sys.exit(
                f"{error}\nStopped early. Saved {saved} detail responses in this run. "
                f"{len(photo_ids) - position} lookups are left. "
                "Run 'triplog fetch' without --fresh to continue."
            )
        save_response(detail_path(DETAILS_DIR, photo_id), response.body)
        saved += 1
        remaining = response.requests_remaining
    print(f"Saved {saved} detail responses in {DETAILS_DIR.as_posix()}")


def save_response(path: Path, body: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    partial_file = path.with_suffix(".partial")
    partial_file.write_bytes(body)
    partial_file.replace(path)


def load(source: Path, details_dir: Path) -> None:
    if not source.is_file():
        sys.exit(f"{source} does not exist. Run 'triplog fetch' first, or pass --from-file.")
    try:
        photos = read_search_response(source)
        details = read_details(details_dir, photos)
        DATABASE.parent.mkdir(parents=True, exist_ok=True)
        stored = replace_photos(DATABASE, photos, source.as_posix(), details)
    except ResponseFormatError as error:
        sys.exit(str(error))

    print(f"Loaded {stored} photos from {source.as_posix()} into {DATABASE.as_posix()}")
    print(f"{len(details)} of {stored} photos have a saved detail response in {details_dir.as_posix()}")


def report() -> None:
    if not DATABASE.is_file():
        sys.exit(f"{DATABASE} does not exist. Run 'triplog load' first.")
    try:
        print(build_report(DATABASE))
    except (duckdb.CatalogException, duckdb.BinderException):
        sys.exit("The dbt models are missing or out of date. Run dbt first. See docs/running.md.")


def main() -> None:
    parser = argparse.ArgumentParser(prog="triplog")
    commands = parser.add_subparsers(dest="command", required=True)
    fetch_parser = commands.add_parser(
        "fetch", help="request the search and photo details that are not saved yet"
    )
    fetch_parser.add_argument(
        "--fresh", action="store_true", help="search again and replace the saved search response"
    )
    load_parser = commands.add_parser("load", help="replace the raw DuckDB table from a JSON file")
    load_parser.add_argument("--from-file", type=Path, default=RAW_FILE, metavar="PATH")
    load_parser.add_argument("--details-dir", type=Path, default=DETAILS_DIR, metavar="FOLDER")
    commands.add_parser("report", help="count the photos that passed and failed the filter")

    arguments = parser.parse_args()
    if arguments.command == "fetch":
        fetch(arguments.fresh)
    elif arguments.command == "load":
        load(arguments.from_file, arguments.details_dir)
    else:
        report()
