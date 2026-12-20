"""Validate photos with a saved detail response, file them under a city, and build locations.

Rules (schema v3.1 and the hourly plan):
- SAMPLE photos are always rejected as sample_data.
- No location at all: rejected, no_location. Only "Japan" (any language): rejected, country_only.
- Usable coordinates decide the city by point-in-polygon against the city boundaries.
  Outside Kyoto, Osaka and Tokyo: rejected, outside_target_cities. A photo found by one
  city's search can be filed under another target city.
- A point shared by 2 or more photos, or a location that is only the city name, is an
  approximate city-centre pin.
- City name only, no coordinates: approximate city-centre pin of the city named in the
  location if it is one of the three, otherwise of the searched city (default, open question).
- Specific place name, no coordinates: looked up with Nominatim when a geocoder is given;
  otherwise left pending.
"""

from dataclasses import dataclass

from triplog.places import (
    VALIDATION_VERSION,
    classify_text,
    is_sample_id,
    named_target_city,
    usable_coordinates,
)

SHARED_POINT_MIN_PHOTOS = 2


@dataclass
class Outcome:
    status: str
    reason: str | None = None
    city_id: str | None = None
    method: str | None = None
    latitude: float | None = None
    longitude: float | None = None
    approximate: bool = False
    source: str | None = None
    precision: str | None = None
    name: str | None = None
    city_check: str | None = None
    geocode_id: int | None = None


def city_of_point(connection, lat: float, lon: float) -> tuple[str | None, bool]:
    """(city_id or None, boundaries_available)."""
    have = connection.execute("select count(*) from core.cities where boundary is not null").fetchone()[0]
    if have == 0:
        return None, False
    row = connection.execute(
        """select city_id from core.cities
           where boundary is not null and ST_Covers(boundary, ST_Point(?, ?))
           order by pull_order limit 1""",
        [lon, lat],
    ).fetchone()
    return (row[0] if row else None), True


def searched_city(connection, photo_id: str) -> str | None:
    row = connection.execute(
        """select d.city_id from core.photo_discoveries d join core.cities c using (city_id)
           where d.photo_id = ? order by c.pull_order, d.first_seen_at limit 1""",
        [photo_id],
    ).fetchone()
    return row[0] if row else None


def city_center(connection, city_id: str) -> tuple[float, float] | None:
    row = connection.execute(
        "select center_latitude, center_longitude from core.cities where city_id = ?", [city_id]
    ).fetchone()
    if row and row[0] is not None:
        return row[0], row[1]
    return None


def shared_points(connection) -> set[tuple[float, float]]:
    rows = connection.execute(
        """select round(unsplash_latitude, 6), round(unsplash_longitude, 6)
           from core.photos
           where detail_status = 'saved' and unsplash_latitude is not null
             and not starts_with(upper(photo_id), 'SAMPLE')
           group by 1, 2 having count(*) >= ?""",
        [SHARED_POINT_MIN_PHOTOS],
    ).fetchall()
    return {(r[0], r[1]) for r in rows}


def _approximate_center(connection, city_id, method, name, precision, source="city_center_default"):
    center = city_center(connection, city_id)
    if center is None:
        return Outcome("pending")
    return Outcome(
        "usable", city_id=city_id, method=method, latitude=center[0], longitude=center[1],
        approximate=True, source=source, precision=precision, name=name, city_check="inside_city",
    )


def decide(connection, photo: dict, shared: set, geocoder=None) -> Outcome:
    pid = photo["photo_id"]
    if is_sample_id(pid):
        return Outcome("rejected", "sample_data")
    if photo["detail_status"] == "not_found":
        return Outcome("rejected", "photo_unavailable")
    if photo["detail_status"] != "saved":
        return Outcome("pending")

    name, city, country = photo["unsplash_location_name"], photo["unsplash_location_city"], photo["unsplash_location_country"]
    lat, lon = photo["unsplash_latitude"], photo["unsplash_longitude"]
    kind = classify_text(name, city, country)
    has_coords = usable_coordinates(lat, lon)

    if not has_coords:
        if kind == "none":
            return Outcome("rejected", "no_location")
        if kind == "country_only":
            return Outcome("rejected", "country_only")
        if kind == "city_only":
            city_id = named_target_city(name, city) or searched_city(connection, pid)
            if city_id is None:
                return Outcome("needs_review")
            return _approximate_center(connection, city_id, "city_name_only", name, "city_center_default")
        # Specific place name without coordinates: Nominatim, only when allowed.
        if geocoder is None:
            return Outcome("pending")
        return geocode_place(connection, photo, geocoder)

    city_id, have_boundaries = city_of_point(connection, lat, lon)
    if not have_boundaries:
        return Outcome("pending")
    if city_id is None:
        return Outcome("rejected", "outside_target_cities", city_check="outside_city")

    is_shared = (round(lat, 6), round(lon, 6)) in shared
    if is_shared or kind == "city_only":
        return _approximate_center(
            connection, city_id, "coordinates_boundary", name,
            "shared_point" if is_shared else "area_centroid", source="unsplash_photo",
        )
    return Outcome(
        "usable", city_id=city_id, method="coordinates_boundary", latitude=lat, longitude=lon,
        approximate=False, source="unsplash_photo", precision="exact", name=name, city_check="inside_city",
    )


def geocode_place(connection, photo: dict, geocoder) -> Outcome:
    name = photo["unsplash_location_name"]
    result = geocoder.lookup(connection, name)
    if result is None:
        return Outcome("pending")
    if not result["found"]:
        return Outcome("rejected", "geocode_failed")
    lat, lon = result["latitude"], result["longitude"]
    city_id, have = city_of_point(connection, lat, lon)
    if not have:
        return Outcome("pending")
    if city_id is None:
        return Outcome("rejected", "outside_target_cities", city_check="outside_city")
    area = result.get("osm_class") in ("boundary", "place") and result.get("osm_place_type") in (
        "administrative", "city", "town", "suburb", "quarter", "province", "state", "country"
    )
    if area:
        outcome = _approximate_center(connection, city_id, "geocoded_boundary", name, "area_centroid", "nominatim_place_name")
        outcome.geocode_id = result["geocode_id"]
        return outcome
    return Outcome(
        "usable", city_id=city_id, method="geocoded_boundary", latitude=lat, longitude=lon,
        approximate=False, source="nominatim_place_name", precision="exact", name=name,
        city_check="inside_city", geocode_id=result["geocode_id"],
    )


def location_for(connection, outcome: Outcome) -> int:
    if outcome.approximate:
        key = f"city-center:{outcome.city_id}"
        spot_key = key
    else:
        key = f"pt:{outcome.latitude:.6f},{outcome.longitude:.6f}"
        spot_key = f"{outcome.latitude:.6f},{outcome.longitude:.6f}"
    row = connection.execute("select location_id, is_approximate from core.locations where location_key = ?", [key]).fetchone()
    if row:
        return row[0]
    district_id, district_method = None, None
    d = connection.execute(
        """select district_id from core.districts where city_id = ? and ST_Covers(boundary, ST_Point(?, ?))
           order by district_id limit 1""",
        [outcome.city_id, outcome.longitude, outcome.latitude],
    ).fetchone()
    if d:
        district_id, district_method = d[0], "point_in_polygon"
    return connection.execute(
        """insert into core.locations (location_key, spot_key, name, city_id, district_id, district_method,
               latitude, longitude, geom, coordinate_source, coordinate_precision, is_approximate,
               city_check, geocode_id)
           values (?, ?, ?, ?, ?, ?, ?, ?, ST_Point(?, ?), ?, ?, ?, ?, ?)
           returning location_id""",
        [
            key, spot_key, None if outcome.approximate else outcome.name, outcome.city_id, district_id,
            district_method, outcome.latitude, outcome.longitude, outcome.longitude, outcome.latitude,
            outcome.source, outcome.precision, outcome.approximate, outcome.city_check, outcome.geocode_id,
        ],
    ).fetchone()[0]


def apply(connection, photo_id: str, outcome: Outcome) -> None:
    location_id = location_for(connection, outcome) if outcome.status == "usable" else None
    connection.execute(
        """update core.photos
           set validation_status = ?, rejection_reason = ?, assigned_city_id = ?, validated_city_id = ?,
               city_assignment_method = ?, location_id = ?, validation_version = ?,
               validated_at = now(), updated_at = now()
           where photo_id = ?""",
        [
            outcome.status, outcome.reason, outcome.city_id, outcome.city_id, outcome.method,
            location_id, VALIDATION_VERSION, photo_id,
        ],
    )


def refresh_shared_counts(connection) -> None:
    connection.execute(
        """update core.locations l set shared_point_photos = s.n
           from (select location_id, count(*) n from core.photos where location_id is not null group by 1) s
           where s.location_id = l.location_id and l.shared_point_photos is distinct from s.n"""
    )


COLUMNS = [
    "photo_id", "detail_status", "unsplash_location_name", "unsplash_location_city", "unsplash_location_country",
    "unsplash_latitude", "unsplash_longitude", "validation_status", "rejection_reason", "location_id",
    "assigned_city_id",
]


def fill_districts(connection) -> None:
    """Give districts to locations stored before the district boundaries were loaded."""
    connection.execute(
        """update core.locations l set district_id = d.district_id, district_method = 'point_in_polygon'
           from core.districts d
           where l.district_id is null and d.city_id = l.city_id and ST_Covers(d.boundary, l.geom)"""
    )


def validate_all(connection, geocoder=None) -> dict:
    """Validate every photo, and re-check earlier results when the evidence changed
    (for example a point that became shared). Returns counts of outcomes."""
    shared = shared_points(connection)
    rows = connection.execute(f"select {', '.join(COLUMNS)} from core.photos order by first_seen_at, photo_id").fetchall()
    counts: dict = {}
    for row in rows:
        photo = dict(zip(COLUMNS, row))
        outcome = decide(connection, photo, shared, geocoder)
        # A photo waiting for Nominatim keeps waiting; never downgrade a decided photo to pending
        # unless it is still undecided.
        if outcome.status == "pending" and photo["validation_status"] == "pending":
            counts["pending"] = counts.get("pending", 0) + 1
            continue
        current_location_key = None
        if photo["location_id"] is not None:
            current_location_key = connection.execute(
                "select location_key from core.locations where location_id = ?", [photo["location_id"]]
            ).fetchone()[0]
        new_key = None
        if outcome.status == "usable":
            new_key = f"city-center:{outcome.city_id}" if outcome.approximate else f"pt:{outcome.latitude:.6f},{outcome.longitude:.6f}"
        unchanged = (
            photo["validation_status"] == outcome.status
            and photo["rejection_reason"] == outcome.reason
            and photo["assigned_city_id"] == outcome.city_id
            and current_location_key == new_key
        )
        if not unchanged:
            apply(connection, photo["photo_id"], outcome)
        label = outcome.status if outcome.status != "rejected" else f"rejected:{outcome.reason}"
        counts[label] = counts.get(label, 0) + 1
    refresh_shared_counts(connection)
    fill_districts(connection)
    return counts
