import argparse
import json
import shutil
import sys
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import duckdb

HERE = Path(__file__).resolve().parent
DEFAULT_DB = HERE.parent / "data" / "triplog.duckdb"
DEFAULT_OUT = HERE / "data" / "shaded.json"
BOUNDARIES_NAME = "city_boundaries.geojson"
DEFAULT_BOUNDARIES = HERE / "data" / BOUNDARIES_NAME

UTM = {"utm_source": "triplog", "utm_medium": "referral"}

SUBJECT_COLUMNS = {
    "temples": "is_temples_shrines",
    "streets": "is_streets",
    "nature": "is_nature_blossoms",
    "architecture": "is_architecture",
    "people": "is_people",
    "food": "is_food",
}
TAG_COLUMNS = ["time_of_day", *SUBJECT_COLUMNS.values()]


def with_utm(url):
    if not url:
        return None
    parts = urlsplit(url)
    query = dict(parse_qsl(parts.query))
    query.update(UTM)
    return urlunsplit(parts._replace(query=urlencode(query)))


def pin_position(photo, city):
    if photo["is_approximate"]:
        return city["center_longitude"], city["center_latitude"]
    if photo["spot_anchor_latitude"] is not None:
        return photo["spot_anchor_longitude"], photo["spot_anchor_latitude"]
    return photo["longitude"], photo["latitude"]


def photo_record(photo, city):
    lng, lat = pin_position(photo, city)
    caption = " ".join((photo["alt_description"] or photo["description"] or "").split())
    return {
        "id": photo["photo_id"],
        "caption": caption[:1].upper() + caption[1:] if caption else None,
        "photographer": photo["photographer_name"],
        "photographerUrl": with_utm(photo["photographer_url"]),
        "photoUrl": with_utm(photo["photo_url"]),
        "src": photo["image_url_small"],
        "thumb": photo["image_url_thumb"],
        "width": photo["width"],
        "height": photo["height"],
        "color": photo["color"],
        "approximate": bool(photo["is_approximate"]),
        "place": photo["location_name"],
        "district": photo["district_name"],
        "lng": lng,
        "lat": lat,
        "time": photo["time_of_day"],
        "subjects": [key for key, column in SUBJECT_COLUMNS.items() if photo[column]],
    }


def build(cities, photos):
    out = []
    for city in cities:
        city_photos = [p for p in photos if p["city_id"] == city["city_id"] and p["image_url_small"]]
        city_photos.sort(key=lambda p: (p["city_rank"] is None, p["city_rank"] or 0, p["photo_id"]))
        out.append({
            "id": city["city_id"],
            "name": city["name_en"],
            "nameJa": city["name_ja"],
            "center": [city["center_longitude"], city["center_latitude"]],
            "photos": [photo_record(p, city) for p in city_photos],
        })
    return {"cities": out}


def rows(connection, sql):
    cursor = connection.execute(sql)
    names = [d[0] for d in cursor.description]
    return [dict(zip(names, values)) for values in cursor.fetchall()]


class MissingTagsError(Exception):
    pass


def require_tag_columns(connection):
    present = {row[0] for row in connection.execute(
        "select column_name from information_schema.columns where table_schema = 'core' and table_name = 'map_photos'").fetchall()}
    missing = [column for column in TAG_COLUMNS if column not in present]
    if missing:
        raise MissingTagsError(
            f"core.map_photos is missing the photo tag columns: {', '.join(missing)}. "
            "The export needs a database with the photo tags.")


def read(db_path):
    with duckdb.connect(str(db_path), read_only=True) as connection:
        require_tag_columns(connection)
        cities = rows(connection, """
            select city_id, name_en, name_ja, center_latitude, center_longitude
            from core.cities order by pull_order, city_id""")
        photos = rows(connection, f"""
            select photo_id, city_id, city_rank, spot_anchor_latitude, spot_anchor_longitude, latitude, longitude,
                   is_approximate, location_name, district_name, description, alt_description,
                   photographer_name, photographer_url, photo_url, image_url_small, image_url_thumb, color, width, height,
                   {", ".join(TAG_COLUMNS)}
            from core.map_photos""")
    return cities, photos


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Export the map photos from a TripLog DuckDB file and copy the city boundary GeoJSON for the shaded city map.")
    parser.add_argument("--db", type=Path, default=DEFAULT_DB, help="TripLog DuckDB file, opened read-only")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT, help="JSON file to write")
    parser.add_argument("--boundaries", type=Path, default=DEFAULT_BOUNDARIES,
                        help=f"city boundary GeoJSON, copied unchanged next to the JSON as {BOUNDARIES_NAME}")
    args = parser.parse_args(argv)
    if not args.db.exists():
        parser.error(f"database not found: {args.db}")
    if not args.boundaries.exists():
        parser.error(f"boundary GeoJSON not found: {args.boundaries}. Run build_city_boundaries.py to make it")

    try:
        cities, photos = read(args.db)
    except MissingTagsError as error:
        parser.exit(1, f"{parser.prog}: error: {error}\n")
    data = build(cities, photos)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    boundaries = args.out.parent / BOUNDARIES_NAME
    if not boundaries.exists() or not args.boundaries.samefile(boundaries):
        shutil.copyfile(args.boundaries, boundaries)
    for city in data["cities"]:
        approximate = sum(p["approximate"] for p in city["photos"])
        print(f"{city['name']}: {len(city['photos'])} photos, {approximate} approximate", file=sys.stderr)
    print(f"Wrote {args.out} and {boundaries}", file=sys.stderr)


if __name__ == "__main__":
    main()
