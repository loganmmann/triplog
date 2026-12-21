"""Export the city boundaries and map photos from a TripLog DuckDB file to the JSON the shaded city map loads.

The database is opened read-only. Run from the repository root:

    uv run python web-shaded/export_shaded_data.py --db data/triplog.duckdb

The export carries no time-of-day or subject fields. They arrive with the tag tables.
"""

import argparse
import json
import sys
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import duckdb

HERE = Path(__file__).resolve().parent
DEFAULT_DB = HERE.parent / "data" / "triplog.duckdb"
DEFAULT_OUT = HERE / "data" / "shaded.json"

UTM = {"utm_source": "triplog", "utm_medium": "referral"}
SIMPLIFY_DEGREES = 0.0004
MAINLAND_RADIUS_DEGREES = 0.6


def with_utm(url):
    if not url:
        return None
    parts = urlsplit(url)
    query = dict(parse_qsl(parts.query))
    query.update(UTM)
    return urlunsplit(parts._replace(query=urlencode(query)))


def round_ring(ring):
    return [[round(x, 5), round(y, 5)] for x, y in ring]


def mainland_polygons(multipolygon, centre_lng, centre_lat):
    """The polygons whose bounding box centre lies near the city centre.

    Tokyo's boundary also holds the Izu and Ogasawara islands, up to 15 degrees away. They are
    left out of the drawing so the three mainland cities fill the overview.
    """
    kept = []
    polygons = multipolygon["coordinates"] if multipolygon["type"] == "MultiPolygon" else [multipolygon["coordinates"]]
    for polygon in polygons:
        xs = [x for x, _ in polygon[0]]
        ys = [y for _, y in polygon[0]]
        mid_lng, mid_lat = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
        if abs(mid_lng - centre_lng) <= MAINLAND_RADIUS_DEGREES and abs(mid_lat - centre_lat) <= MAINLAND_RADIUS_DEGREES:
            kept.append([round_ring(ring) for ring in polygon])
    return kept


def pin_position(photo, city):
    """Exact photos sit on their spot anchor. Approximate photos sit on the city centre."""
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
            "boundary": mainland_polygons(json.loads(city["boundary_geojson"]), city["center_longitude"], city["center_latitude"]),
            "photos": [photo_record(p, city) for p in city_photos],
        })
    return {"cities": out}


def rows(connection, sql):
    cursor = connection.execute(sql)
    names = [d[0] for d in cursor.description]
    return [dict(zip(names, values)) for values in cursor.fetchall()]


def read(db_path):
    with duckdb.connect(str(db_path), read_only=True) as connection:
        connection.execute("load spatial")
        cities = rows(connection, f"""
            select city_id, name_en, name_ja, center_latitude, center_longitude,
                   ST_AsGeoJSON(ST_SimplifyPreserveTopology(boundary, {SIMPLIFY_DEGREES})) as boundary_geojson
            from core.cities order by pull_order, city_id""")
        photos = rows(connection, """
            select photo_id, city_id, city_rank, spot_anchor_latitude, spot_anchor_longitude, latitude, longitude,
                   is_approximate, location_name, district_name, description, alt_description,
                   photographer_name, photographer_url, photo_url, image_url_small, image_url_thumb, color, width, height
            from core.map_photos""")
    return cities, photos


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--db", type=Path, default=DEFAULT_DB, help="TripLog DuckDB file, opened read-only")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT, help="JSON file to write")
    args = parser.parse_args(argv)
    if not args.db.exists():
        parser.error(f"database not found: {args.db}")

    data = build(*read(args.db))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    for city in data["cities"]:
        approximate = sum(p["approximate"] for p in city["photos"])
        print(f"{city['name']}: {len(city['photos'])} photos, {approximate} approximate, {len(city['boundary'])} boundary parts", file=sys.stderr)
    print(f"Wrote {args.out}", file=sys.stderr)


if __name__ == "__main__":
    main()
