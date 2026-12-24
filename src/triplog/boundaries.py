"""One-time loader for city and district boundaries from OpenStreetMap, via Nominatim.

Free OSM data only. Requests go to Nominatim one at a time, at most one per second,
with an identifying User-Agent, and every answer is cached in ops.geocode_cache, so a
second run makes no request for a boundary that is already stored.

    uv run python -m triplog.boundaries --database data/triplog.duckdb
    uv run python -m triplog.boundaries --districts          # also the wards
    uv run python -m triplog.boundaries --from-dir DIR       # offline, from saved Nominatim JSON
    uv run python -m triplog.boundaries --missing-only      # only cities that have no boundary yet
"""

import argparse
import json
import sys
import time
import unicodedata
from pathlib import Path

import httpx

from triplog.cities import CITIES
from triplog.db import DEFAULT_DATABASE, connect
from triplog.migrate import migrate

NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
USER_AGENT = "TripLog-portfolio-project/0.1 (local data engineering prototype)"
MIN_SECONDS_BETWEEN_REQUESTS = 1.1

# Which Nominatim result is the city. Tokyo has no city boundary of its own in OSM;
# the Tokyo Metropolis (東京都, admin_level 4) is used, islands included.
CITY_LOOKUPS = {
    city["city_id"]: {city["nominatim_field"]: city["name_en"], "country": "Japan"} for city in CITIES
}
CITY_OSM_IDS = {city["city_id"]: ("relation", city["osm_relation_id"]) for city in CITIES}
CITY_JA = {city["city_id"]: city["name_ja"] for city in CITIES}

# Districts: the wards (区). Kyoto 11, Osaka 24, Tokyo 23 special wards. OSM spells them
# in Japanese; the English name is derived below.
DISTRICTS = {city["city_id"]: city["districts"] for city in CITIES if "districts" in city}


def normalize(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


class Nominatim:
    """Small client: one request at a time, at least 1 second apart."""

    def __init__(self, transport: httpx.BaseTransport | None = None):
        self.client = httpx.Client(headers={"User-Agent": USER_AGENT}, timeout=60, transport=transport)
        self.last_request = 0.0
        self.requests = 0

    def search(self, params: dict) -> tuple[int, list]:
        wait = MIN_SECONDS_BETWEEN_REQUESTS - (time.monotonic() - self.last_request)
        if self.last_request and wait > 0:
            time.sleep(wait)
        self.last_request = time.monotonic()
        self.requests += 1
        response = self.client.get(NOMINATIM_URL, params={**params, "format": "jsonv2"})
        if response.status_code != 200:
            raise RuntimeError(f"Nominatim returned HTTP {response.status_code}.")
        return response.status_code, response.json()


def cached(connection, kind: str, key: str):
    row = connection.execute(
        "select response from ops.geocode_cache where query_kind = ? and query_normalized = ?",
        [kind, key],
    ).fetchone()
    return json.loads(row[0]) if row else None


def store_cache(connection, kind: str, key: str, query_text: str, params: dict, results: list, response_id=None):
    first = results[0] if results else {}
    connection.execute(
        """insert into ops.geocode_cache (query_kind, query_text, query_normalized, params, found, result_count,
               latitude, longitude, osm_type, osm_id, osm_class, osm_place_type, display_name, response, response_id)
           values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
           on conflict (query_kind, query_normalized) do nothing""",
        [
            kind, query_text, key, json.dumps(params, ensure_ascii=False), bool(results), len(results),
            float(first["lat"]) if first.get("lat") else None,
            float(first["lon"]) if first.get("lon") else None,
            first.get("osm_type"), first.get("osm_id"), first.get("category"),
            first.get("type"), first.get("display_name"), json.dumps(results, ensure_ascii=False), response_id,
        ],
    )


def store_raw(connection, endpoint: str, params: dict, status: int, results, city_id: str | None, source_file=None) -> int:
    body = json.dumps(results, ensure_ascii=False)
    return connection.execute(
        """insert into raw.api_responses (service, endpoint, request_params, city_id, http_status, body, source_file)
           values ('nominatim', ?, ?, ?, ?, ?, ?) returning response_id""",
        [endpoint, json.dumps(params, ensure_ascii=False), city_id, status, body, source_file],
    ).fetchone()[0]


def pick_boundary(results: list, want: tuple[str, int] | None = None) -> dict | None:
    """Pick the administrative boundary polygon from a Nominatim answer."""
    candidates = [
        r for r in results
        if isinstance(r.get("geojson"), dict) and r["geojson"].get("type") in ("Polygon", "MultiPolygon")
    ]
    if want:
        for r in candidates:
            if (r.get("osm_type"), r.get("osm_id")) == want:
                return r
    for r in candidates:
        if r.get("category") == "boundary" and r.get("osm_type") == "relation":
            return r
    return candidates[0] if candidates else None


def fetch(connection, nominatim: Nominatim | None, kind: str, key: str, params: dict, city_id: str, offline: dict | None):
    hit = cached(connection, kind, key)
    if hit is not None:
        return hit
    if offline is not None:
        results = offline.get(key)
        if results is None:
            return None
        status, source = 200, offline.get("_files", {}).get(key)
    else:
        if nominatim is None:
            return None
        full = {**params, "polygon_geojson": 1, "addressdetails": 1, "limit": 5}
        status, results = nominatim.search(full)
        source = None
        params = full
    response_id = store_raw(connection, "nominatim_search", params, status, results, city_id, source)
    store_cache(connection, kind, key, key, params, results, response_id)
    connection.execute(
        """insert into ops.api_requests (service, endpoint, city_id, http_status, outcome, response_id)
           values ('nominatim', 'nominatim_search', ?, ?, 'ok', ?)""",
        [city_id, status, response_id],
    )
    return results


def load_offline_dir(directory: Path) -> dict:
    """Saved answers named city_<city>.json and district_<city>_<name>.json."""
    saved: dict = {"_files": {}}
    for path in sorted(directory.glob("*.json")):
        stem = path.stem
        if stem.startswith("city_"):
            key = f"city:{stem[5:].lower()}"
        elif stem.startswith("district_"):
            _, city, name = stem.split("_", 2)
            key = f"district:{city.lower()}:{name}"
        else:
            continue
        saved[key] = json.loads(path.read_text(encoding="utf-8"))
        saved["_files"][key] = path.as_posix()
    return saved


def set_city_boundary(connection, city_id: str, result: dict) -> None:
    connection.execute(
        """update core.cities
           set boundary = ST_Multi(ST_MakeValid(ST_GeomFromGeoJSON(?))),
               boundary_source = 'nominatim_polygon', boundary_fetched_at = now(),
               osm_type = ?, osm_id = ?,
               center_latitude = coalesce(center_latitude, ?),
               center_longitude = coalesce(center_longitude, ?)
           where city_id = ?""",
        [
            json.dumps(result["geojson"]), result.get("osm_type"), result.get("osm_id"),
            float(result["lat"]), float(result["lon"]), city_id,
        ],
    )


def upsert_district(connection, city_id: str, name_ja: str, result: dict) -> None:
    english = result.get("name") if result.get("name") and result.get("name").isascii() else f"{name_ja}"
    district_id = f"{city_id}-{result.get('osm_type', 'r')[0]}{result['osm_id']}"
    connection.execute(
        """insert into core.districts (district_id, city_id, name_en, name_ja, osm_type, osm_id, admin_level, boundary, boundary_source)
           values (?, ?, ?, ?, ?, ?, ?, ST_Multi(ST_MakeValid(ST_GeomFromGeoJSON(?))), 'nominatim_polygon')
           on conflict (district_id) do nothing""",
        [
            district_id, city_id, english, name_ja, result["osm_type"], result["osm_id"],
            (result.get("extratags") or {}).get("admin_level"), json.dumps(result["geojson"]),
        ],
    )


def load_boundaries(database=DEFAULT_DATABASE, districts: bool = False, from_dir: Path | None = None,
                   transport=None, cities: list[str] | None = None, missing_only: bool = False) -> dict:
    migrate(database)
    offline = load_offline_dir(from_dir) if from_dir else None
    nominatim = None if offline is not None else Nominatim(transport)
    report: dict = {"cities": {}, "districts": {}, "missing": []}
    try:
        with connect(database) as connection:
            for city_id in cities or list(CITY_LOOKUPS):
                if missing_only and connection.execute(
                    "select boundary is not null from core.cities where city_id = ?", [city_id]
                ).fetchone() == (True,):
                    report.setdefault("skipped", []).append(city_id)
                    continue
                key = f"city:{city_id}"
                results = fetch(connection, nominatim, "city_boundary", key, CITY_LOOKUPS[city_id], city_id, offline)
                chosen = pick_boundary(results or [], CITY_OSM_IDS.get(city_id))
                if chosen is None:
                    report["missing"].append(key)
                else:
                    set_city_boundary(connection, city_id, chosen)
                row = connection.execute(
                    "select osm_type, osm_id, boundary is not null from core.cities where city_id = ?", [city_id]
                ).fetchone()
                report["cities"][city_id] = row
                if not districts:
                    continue
                loaded = 0
                for name_ja in DISTRICTS.get(city_id, []):
                    dkey = f"district:{city_id}:{name_ja}"
                    params = {"q": f"{name_ja}, {CITY_JA[city_id]}", "countrycodes": "jp"}
                    dresults = fetch(connection, nominatim, "district_boundary", dkey, params, city_id, offline)
                    chosen = pick_boundary([r for r in (dresults or []) if r.get("name") == name_ja])
                    if chosen is None or chosen.get("osm_type") not in ("relation", "way"):
                        report["missing"].append(dkey)
                        continue
                    upsert_district(connection, city_id, name_ja, chosen)
                    loaded += 1
                report["districts"][city_id] = loaded
    finally:
        if nominatim is not None:
            report["nominatim_requests"] = nominatim.requests
            nominatim.client.close()
    return report


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="triplog-boundaries", description=__doc__.splitlines()[0])
    parser.add_argument("--database", type=Path, default=DEFAULT_DATABASE)
    parser.add_argument("--districts", action="store_true", help="also load the ward boundaries (58 more requests)")
    parser.add_argument("--from-dir", type=Path, help="read saved Nominatim answers instead of calling Nominatim")
    parser.add_argument("--missing-only", action="store_true",
                        help="skip cities whose boundary is already stored, and their districts")
    arguments = parser.parse_args(argv)
    report = load_boundaries(arguments.database, arguments.districts, arguments.from_dir,
                             missing_only=arguments.missing_only)
    print(json.dumps(report, ensure_ascii=False, indent=2, default=str))
    if report["missing"]:
        print("Boundaries not found:", ", ".join(report["missing"]), file=sys.stderr)


if __name__ == "__main__":
    sys.exit(main())
