"""The 11 cities added by migration 0004, and how the hourly pull treats paused cities."""

import json
import shutil
from pathlib import Path

import httpx

from triplog.db import connect
from triplog.hourly import pull
from triplog.migrate import migrate
from triplog.places import classify_text, named_target_city

from test_hourly_pull import FakeUnsplash, kyoto_detail, scalar

MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"
NEW_CITIES = [
    ("nagoya", 4), ("hiroshima", 5), ("nagasaki", 6), ("naha", 7), ("yokohama", 8), ("kobe", 9),
    ("kanazawa", 10), ("sendai", 11), ("sapporo", 12), ("fukuoka", 13), ("nara", 14),
]


def run(db, fake, **kwargs):
    return pull(db, transport=httpx.MockTransport(fake), use_nominatim=False, access_key="fake-key", **kwargs)


def test_new_cities_are_seeded_paused_with_the_usual_limits(migrated_db):
    with connect(migrated_db, read_only=True) as c:
        rows = c.execute(
            """select c.city_id, c.pull_order, c.search_query = c.name_en, c.name_ja is not null,
                      c.target_usable_photos, c.max_photos_per_spot, c.spot_radius_m, c.boundary is null,
                      s.state, s.next_search_page
               from core.cities c join ops.city_pull_state s using (city_id)
               where c.pull_order > 3 order by c.pull_order"""
        ).fetchall()
        first = c.execute(
            "select c.city_id, s.state from core.cities c join ops.city_pull_state s using (city_id) where pull_order <= 3 order by pull_order"
        ).fetchall()
    assert [r[0:2] for r in rows] == NEW_CITIES
    assert all(r[2:] == (True, True, 100, 10, 50.0, True, "paused", 1) for r in rows)
    assert first == [("kyoto", "waiting"), ("osaka", "waiting"), ("tokyo", "waiting")]


def test_migration_runs_on_a_database_that_already_records_0003(tmp_path):
    db = tmp_path / "tagged.duckdb"
    only_0002 = tmp_path / "migrations"
    only_0002.mkdir()
    shutil.copy(MIGRATIONS / "0002_v3_1_schema.sql", only_0002)
    assert migrate(db, only_0002) == ["0002_v3_1_schema"]
    with connect(db) as c:
        c.execute("insert into ops.schema_migrations (migration_id, description) values ('0003_photo_tags', 'photo tags')")
        before = c.execute("select * from core.cities order by city_id").fetchall()
        state_before = c.execute("select * from ops.city_pull_state order by city_id").fetchall()
    assert migrate(db) == ["0004_add_eleven_cities"]
    assert migrate(db) == []
    with connect(db, read_only=True) as c:
        assert c.execute("select * from core.cities where pull_order <= 3 order by city_id").fetchall() == before
        assert c.execute(
            "select * from ops.city_pull_state where city_id in ('kyoto', 'osaka', 'tokyo') order by city_id"
        ).fetchall() == state_before
        assert c.execute("select migration_id from ops.schema_migrations order by 1").fetchall() == [
            ("0002_v3_1_schema",), ("0003_photo_tags",), ("0004_add_eleven_cities",)]


def mark_first_three_done(db):
    with connect(db) as c:
        c.execute("update ops.city_pull_state set state = 'exhausted' where city_id in ('kyoto', 'osaka', 'tokyo')")


def test_paused_cities_are_not_searched_and_the_run_has_nothing_to_do(bounded_db):
    mark_first_three_done(bounded_db)
    fake = FakeUnsplash({}, {})
    summary = run(bounded_db, fake)
    assert summary["status"] == "nothing_to_do"
    assert fake.calls == []


def unpause(db, city_id):
    with connect(db) as c:
        c.execute("update ops.city_pull_state set state = 'waiting' where city_id = ?", [city_id])


def test_unpaused_city_without_a_boundary_is_not_searched(bounded_db):
    mark_first_three_done(bounded_db)
    unpause(bounded_db, "nagoya")
    fake = FakeUnsplash({}, {})
    run(bounded_db, fake)
    assert fake.calls == []


def test_unpaused_city_with_a_boundary_is_searched_by_its_name(bounded_db):
    mark_first_three_done(bounded_db)
    unpause(bounded_db, "nagoya")
    with connect(bounded_db) as c:
        c.execute(
            """update core.cities set boundary = ST_Multi(ST_GeomFromGeoJSON(?)), boundary_source = 'nominatim_polygon',
                   center_latitude = 35.18, center_longitude = 136.90 where city_id = 'nagoya'""",
            [json.dumps({"type": "Polygon", "coordinates": [[[136.7, 35.0], [137.1, 35.0], [137.1, 35.3], [136.7, 35.3], [136.7, 35.0]]]})],
        )
    fake = FakeUnsplash({("Nagoya", 1): ["n1"]}, {"n1": kyoto_detail("n1", 1)})
    run(bounded_db, fake, max_requests=1)
    assert fake.calls == [("search", "Nagoya", 1)]
    assert scalar(bounded_db, "select state from ops.city_pull_state where city_id = 'nagoya'") != "paused"


def test_new_city_names_are_city_only_and_name_their_city():
    assert classify_text("Nagoya, Japan", "Nagoya", "Japan") == "city_only"
    assert classify_text("広島市", None, "日本") == "city_only"
    assert named_target_city("Nara, Japan", "Nara") == "nara"
    assert named_target_city("Kanazawa", None) == "kanazawa"
    assert classify_text("Nagoya Castle, Nagoya, Japan", "Nagoya", "Japan") == "specific"


def saved_city(osm_id, name):
    return [{
        "osm_type": "relation", "osm_id": osm_id, "category": "boundary", "type": "administrative",
        "name": name, "lat": "35.18", "lon": "136.90",
        "geojson": {"type": "Polygon", "coordinates": [[[136.7, 35.0], [137.1, 35.0], [137.1, 35.3], [136.7, 35.3], [136.7, 35.0]]]},
    }]


def test_missing_only_loads_new_cities_and_leaves_stored_boundaries_alone(bounded_db, tmp_path):
    from triplog.boundaries import CITY_LOOKUPS, CITY_OSM_IDS, load_boundaries

    assert [c for c, _ in NEW_CITIES] == list(CITY_LOOKUPS)[3:]
    assert all(CITY_OSM_IDS[c][0] == "relation" for c, _ in NEW_CITIES)
    saved = tmp_path / "saved"
    saved.mkdir()
    for city, _ in NEW_CITIES:
        (saved / f"city_{city}.json").write_text(json.dumps(saved_city(CITY_OSM_IDS[city][1], city)), encoding="utf-8")
    (saved / "city_kyoto.json").write_text(json.dumps(saved_city(1, "Kyoto")), encoding="utf-8")

    with connect(bounded_db, read_only=True) as c:
        before = c.execute("select * from core.cities where pull_order <= 3 order by city_id").fetchall()
    report = load_boundaries(bounded_db, from_dir=saved, missing_only=True)
    assert sorted(report["skipped"]) == ["kyoto", "osaka", "tokyo"]
    assert report["missing"] == []
    with connect(bounded_db, read_only=True) as c:
        assert c.execute("select * from core.cities where pull_order <= 3 order by city_id").fetchall() == before
        loaded = c.execute(
            "select city_id, osm_id, boundary is not null, center_latitude is not null from core.cities where pull_order > 3 order by pull_order"
        ).fetchall()
    assert loaded == [(city, CITY_OSM_IDS[city][1], True, True) for city, _ in NEW_CITIES]


def test_districts_flag_loads_wards_for_the_first_three_cities_only(bounded_db, tmp_path):
    from triplog.boundaries import DISTRICTS, load_boundaries

    assert set(DISTRICTS) == {"kyoto", "osaka", "tokyo"}
    saved = tmp_path / "saved"
    saved.mkdir()
    report = load_boundaries(bounded_db, districts=True, from_dir=saved, missing_only=True)
    assert report["districts"] == {city: 0 for city, _ in NEW_CITIES}
    assert not any(key.startswith("district:") for key in report["missing"])
