import argparse
import json
import sys
from pathlib import Path

from triplog.db import connect

HERE = Path(__file__).resolve().parent
DEFAULT_DB = HERE.parent / "data" / "triplog.duckdb"
DEFAULT_OUT = HERE / "data" / "city_boundaries.geojson"
FAR_ISLAND_RADIUS_DEGREES = 0.6
LOAD_COMMAND = "uv run python -m triplog.boundaries --missing-only"


def is_far_island(polygon, center_lng, center_lat):
    xs = [x for x, _ in polygon[0]]
    ys = [y for _, y in polygon[0]]
    mid_lng, mid_lat = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
    return abs(mid_lng - center_lng) > FAR_ISLAND_RADIUS_DEGREES or abs(mid_lat - center_lat) > FAR_ISLAND_RADIUS_DEGREES


def feature(city):
    geometry = json.loads(city["geojson"])
    if geometry["type"] == "Polygon":
        geometry = {"type": "MultiPolygon", "coordinates": [geometry["coordinates"]]}
    lng, lat = city["center_longitude"], city["center_latitude"]
    flags = [is_far_island(polygon, lng, lat) for polygon in geometry["coordinates"]]
    return {
        "type": "Feature",
        "id": city["city_id"],
        "properties": {
            "city_id": city["city_id"],
            "name_en": city["name_en"],
            "name_ja": city["name_ja"],
            "center": [lng, lat],
            "part_count": len(flags),
            "far_island_part_count": sum(flags),
            "part_is_far_island": flags,
        },
        "geometry": geometry,
    }


def build(cities):
    return {
        "type": "FeatureCollection",
        "coordinate_order": "[longitude, latitude], WGS84 (EPSG:4326)",
        "far_island_rule": f"A part is a far island when the midpoint of its bounding box is more than {FAR_ISLAND_RADIUS_DEGREES} degrees of longitude or latitude from the city centre. part_is_far_island lists one true or false per MultiPolygon part, in part order.",
        "features": [feature(city) for city in cities],
    }


def read(db_path):
    with connect(db_path, read_only=True) as connection:
        cursor = connection.execute("""
            select city_id, name_en, name_ja, center_longitude, center_latitude, ST_AsGeoJSON(boundary) as geojson
            from core.cities order by pull_order, city_id""")
        names = [d[0] for d in cursor.description]
        return [dict(zip(names, values)) for values in cursor.fetchall()]


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Build the city boundary GeoJSON for the shaded city map from a TripLog DuckDB file.")
    parser.add_argument("--db", type=Path, default=DEFAULT_DB, help="TripLog DuckDB file, opened read-only")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT, help="GeoJSON file to write")
    args = parser.parse_args(argv)
    if not args.db.exists():
        parser.error(f"database not found: {args.db}")

    cities = read(args.db)
    missing = [city["city_id"] for city in cities if city["geojson"] is None]
    if missing:
        parser.exit(1, f"{parser.prog}: error: no stored boundary for {', '.join(missing)}. "
                       f"Load them with: {LOAD_COMMAND}\n")
    data = build(cities)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    for item in data["features"]:
        properties = item["properties"]
        print(f"{properties['name_en']}: {properties['part_count']} parts, "
              f"{properties['far_island_part_count']} far islands", file=sys.stderr)
    print(f"Wrote {args.out}", file=sys.stderr)


if __name__ == "__main__":
    main()
