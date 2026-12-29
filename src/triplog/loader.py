import json
import re
from dataclasses import dataclass
from pathlib import Path

import duckdb

SAFE_PHOTO_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")

CREATE_TABLE = """
create or replace table raw.unsplash_photos (
    photo_id varchar primary key,
    description varchar,
    alt_description varchar,
    photographer_name varchar,
    photographer_url varchar,
    photo_url varchar,
    image_url_raw varchar,
    image_url_full varchar,
    image_url_regular varchar,
    image_url_small varchar,
    image_url_thumb varchar,
    location_name varchar,
    location_city varchar,
    location_country varchar,
    latitude double,
    longitude double,
    source_file varchar not null,
    detail_file varchar,
    loaded_at timestamptz not null default current_timestamp
)
"""

INSERT_PHOTO = """
insert or replace into raw.unsplash_photos by name
select
    $photo_id as photo_id,
    $description as description,
    $alt_description as alt_description,
    $photographer_name as photographer_name,
    $photographer_url as photographer_url,
    $photo_url as photo_url,
    $image_url_raw as image_url_raw,
    $image_url_full as image_url_full,
    $image_url_regular as image_url_regular,
    $image_url_small as image_url_small,
    $image_url_thumb as image_url_thumb,
    $location_name as location_name,
    $location_city as location_city,
    $location_country as location_country,
    $latitude as latitude,
    $longitude as longitude,
    $source_file as source_file,
    $detail_file as detail_file
"""


class ResponseFormatError(Exception):
    pass


@dataclass(frozen=True)
class SavedDetail:
    path: Path
    photo: dict


def read_search_response(path: Path) -> list[dict]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as error:
        raise ResponseFormatError(f"{path} is not valid JSON.") from error
    if not isinstance(payload, dict) or not isinstance(payload.get("results"), list):
        raise ResponseFormatError(f"{path} has no results list, so it is not a search response.")
    for photo in payload["results"]:
        photo_id = photo.get("id") if isinstance(photo, dict) else None
        if not isinstance(photo_id, str) or not SAFE_PHOTO_ID.fullmatch(photo_id):
            raise ResponseFormatError(f"{path} has a photo with a missing or unsafe id: {photo_id!r}.")
    return payload["results"]


def parse_detail(body: bytes, photo_id: str) -> dict:
    try:
        photo = json.loads(body)
    except ValueError:
        photo = None
    if not isinstance(photo, dict) or photo.get("id") != photo_id:
        raise ResponseFormatError(f"The detail response for photo {photo_id} is not valid.")
    return photo


def detail_path(details_dir: Path, photo_id: str) -> Path:
    return details_dir / f"{photo_id}.json"


def read_details(details_dir: Path, photos: list[dict]) -> dict[str, SavedDetail]:
    """Read the saved detail responses for these photos. Photos without one are left out."""
    details = {}
    for photo in photos:
        path = detail_path(details_dir, photo["id"])
        if not path.is_file():
            continue
        try:
            details[photo["id"]] = SavedDetail(path, parse_detail(path.read_bytes(), photo["id"]))
        except ResponseFormatError as error:
            raise ResponseFormatError(f"{error} Delete {path.as_posix()} and fetch it again.") from None
    return details


def photo_row(photo: dict, source_file: str, detail: SavedDetail | None) -> dict:
    """Flatten one search result. Unsplash may omit location or send it as null.

    A saved detail response decides the location, even when it has none.
    """
    user = photo["user"]
    urls = photo["urls"]
    location = (detail.photo if detail else photo).get("location") or {}
    position = location.get("position") or {}
    return {
        "photo_id": photo["id"],
        "description": photo.get("description"),
        "alt_description": photo.get("alt_description"),
        "photographer_name": user["name"],
        "photographer_url": user["links"]["html"],
        "photo_url": photo["links"]["html"],
        "image_url_raw": urls["raw"],
        "image_url_full": urls["full"],
        "image_url_regular": urls["regular"],
        "image_url_small": urls["small"],
        "image_url_thumb": urls["thumb"],
        "location_name": location.get("name"),
        "location_city": location.get("city"),
        "location_country": location.get("country"),
        "latitude": position.get("latitude"),
        "longitude": position.get("longitude"),
        "source_file": source_file,
        "detail_file": detail.path.as_posix() if detail else None,
    }


def replace_photos(
    database: Path, photos: list[dict], source_file: str, details: dict[str, SavedDetail]
) -> int:
    """Replace the raw table with these photos and return the stored row count."""
    try:
        rows = [photo_row(photo, source_file, details.get(photo["id"])) for photo in photos]
    except KeyError as error:
        raise ResponseFormatError(f"{source_file} has a photo without the field {error}.") from error

    with duckdb.connect(str(database)) as connection:
        connection.execute("begin")
        connection.execute("create schema if not exists raw")
        connection.execute(CREATE_TABLE)
        for row in rows:
            connection.execute(INSERT_PHOTO, row)
        connection.execute("commit")
        return connection.execute("select count(*) from raw.unsplash_photos").fetchone()[0]
