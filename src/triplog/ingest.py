"""Store Unsplash responses append-only in raw.api_responses and upsert photos by photo_id."""

import hashlib
import json
from datetime import datetime

from triplog.places import clean, is_sample_id, location_status, usable_coordinates


def append_response(
    connection,
    endpoint: str,
    body: dict | list | bytes | str,
    *,
    run_id: int | None = None,
    city_id: str | None = None,
    photo_id: str | None = None,
    params: dict | None = None,
    http_status: int | None = 200,
    source_file: str | None = None,
    fetched_at: datetime | None = None,
    skip_if_imported: bool = False,
) -> int | None:
    """Append one response. With skip_if_imported, a file already imported is not appended again."""
    if isinstance(body, bytes):
        body = body.decode("utf-8")
    if not isinstance(body, str):
        body = json.dumps(body, ensure_ascii=False)
    digest = hashlib.sha256(body.encode("utf-8")).hexdigest()
    if skip_if_imported and source_file is not None:
        existing = connection.execute(
            "select response_id from raw.api_responses where source_file = ? and body_sha256 = ? limit 1",
            [source_file, digest],
        ).fetchone()
        if existing:
            return None
    return connection.execute(
        """insert into raw.api_responses (run_id, service, endpoint, request_params, city_id, photo_id,
               http_status, body, body_sha256, source_file, fetched_at)
           values (?, 'unsplash', ?, ?, ?, ?, ?, ?, ?, ?, coalesce(?, current_timestamp))
           returning response_id""",
        [
            run_id, endpoint, json.dumps(params, ensure_ascii=False) if params is not None else None,
            city_id, photo_id, http_status, body, digest, source_file, fetched_at,
        ],
    ).fetchone()[0]


def _number(value):
    try:
        return float(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def _int(value):
    try:
        return int(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def photo_fields(photo: dict) -> dict:
    user = photo.get("user") or {}
    urls = photo.get("urls") or {}
    links = photo.get("links") or {}
    exif = photo.get("exif") or {}
    location = photo.get("location") or {}
    position = location.get("position") or {}
    lat, lon = _number(position.get("latitude")), _number(position.get("longitude"))
    if (lat is None) != (lon is None):
        lat = lon = None
    name, city, country = clean(location.get("name")), clean(location.get("city")), clean(location.get("country"))
    return {
        "description": photo.get("description"),
        "alt_description": photo.get("alt_description"),
        "width": _int(photo.get("width")),
        "height": _int(photo.get("height")),
        "color": photo.get("color"),
        "photographer_name": user.get("name"),
        "photographer_username": user.get("username"),
        "photographer_url": (user.get("links") or {}).get("html"),
        "photo_url": links.get("html"),
        "image_url_raw": urls.get("raw"),
        "image_url_full": urls.get("full"),
        "image_url_regular": urls.get("regular"),
        "image_url_small": urls.get("small"),
        "image_url_thumb": urls.get("thumb"),
        "camera_make": exif.get("make"),
        "camera_model": exif.get("model"),
        "exposure_time": exif.get("exposure_time"),
        "aperture": _number(exif.get("aperture")),
        "focal_length": _number(exif.get("focal_length")),
        "iso": _int(exif.get("iso")),
        "uploaded_at": photo.get("created_at"),
        "unsplash_location_name": name,
        "unsplash_location_city": city,
        "unsplash_location_country": country,
        "unsplash_latitude": lat,
        "unsplash_longitude": lon,
        "location_status": location_status(name, city, country, usable_coordinates(lat, lon)),
    }


def upsert_discovered(connection, photo: dict, run_id: int | None, seen_at: datetime | None = None) -> bool:
    """Insert a photo seen in a search, or refresh last_seen_at. Returns True if it is new.

    Search results are abbreviated (no location), so location fields are only written
    from detail responses.
    """
    photo_id = photo["id"]
    exists = connection.execute("select 1 from core.photos where photo_id = ?", [photo_id]).fetchone()
    if exists:
        connection.execute(
            "update core.photos set last_seen_at = coalesce(?, current_timestamp) where photo_id = ?",
            [seen_at, photo_id],
        )
        return False
    fields = photo_fields(photo)
    for key in list(fields):
        if key.startswith("unsplash_") or key == "location_status":
            fields[key] = None
    columns = ["photo_id", *fields, "first_seen_run_id"]
    values = [photo_id, *fields.values(), run_id]
    placeholders = ", ".join("?" for _ in columns)
    connection.execute(
        f"insert into core.photos ({', '.join(columns)}, first_seen_at, last_seen_at) "
        f"values ({placeholders}, coalesce(?, current_timestamp), coalesce(?, current_timestamp))",
        [*values, seen_at, seen_at],
    )
    if is_sample_id(photo_id):
        mark_sample(connection, photo_id)
    return True


def mark_sample(connection, photo_id: str) -> None:
    connection.execute(
        """update core.photos set validation_status = 'rejected', rejection_reason = 'sample_data',
               assigned_city_id = null, city_assignment_method = null, location_id = null, updated_at = now()
           where photo_id = ?""",
        [photo_id],
    )


def upsert_detail(
    connection,
    photo: dict,
    response_id: int | None,
    run_id: int | None = None,
    seen_at: datetime | None = None,
) -> None:
    """Store the detail response's fields on the photo. SAMPLE photos stay rejected as sample_data."""
    photo_id = photo["id"]
    if not connection.execute("select 1 from core.photos where photo_id = ?", [photo_id]).fetchone():
        upsert_discovered(connection, photo, run_id, seen_at)
    fields = photo_fields(photo)
    assignments = ", ".join(f"{column} = ?" for column in fields)
    connection.execute(
        f"""update core.photos set {assignments}, detail_status = 'saved', detail_response_id = ?,
                detail_attempts = detail_attempts + case when detail_status = 'saved' then 0 else 1 end,
                updated_at = now()
            where photo_id = ?""",
        [*fields.values(), response_id, photo_id],
    )
    if is_sample_id(photo_id):
        mark_sample(connection, photo_id)


def mark_not_found(connection, photo_id: str) -> None:
    """A 404 on the detail lookup: recorded once and never retried."""
    connection.execute(
        """update core.photos set detail_status = 'not_found', detail_attempts = detail_attempts + 1,
               validation_status = 'rejected', rejection_reason = 'photo_unavailable', updated_at = now()
           where photo_id = ? and not starts_with(upper(photo_id), 'SAMPLE')""",
        [photo_id],
    )
    connection.execute(
        "update core.photos set detail_attempts = detail_attempts + 1 where photo_id = ? and starts_with(upper(photo_id), 'SAMPLE')",
        [photo_id],
    )


def record_discovery(
    connection, photo_id: str, city_id: str, page: int, position: int | None, run_id: int | None,
    seen_at: datetime | None = None,
) -> None:
    connection.execute(
        """insert into core.photo_discoveries (photo_id, city_id, search_page, result_position, first_run_id, first_seen_at)
           values (?, ?, ?, ?, ?, coalesce(?, current_timestamp))
           on conflict (photo_id, city_id, search_page) do nothing""",
        [photo_id, city_id, page, position, run_id, seen_at],
    )
