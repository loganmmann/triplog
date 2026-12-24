import importlib.util
import json
import shutil
import subprocess
from pathlib import Path

import duckdb
import pytest
from conftest import web_script

WEB = Path(__file__).resolve().parents[1] / "web-shaded"
SCRIPT = WEB / "export_shaded_data.py"
FILTER_MODULE = WEB / "js" / "filter.js"
spec = importlib.util.spec_from_file_location("export_shaded_data", SCRIPT)
export_shaded_data = importlib.util.module_from_spec(spec)
spec.loader.exec_module(export_shaded_data)

CITY = {
    "city_id": "tokyo", "name_en": "Tokyo", "name_ja": "東京都",
    "center_latitude": 35.68, "center_longitude": 139.76,
}


def photo(photo_id, approximate, rank, **overrides):
    row = {
        "photo_id": photo_id, "city_id": "tokyo", "city_rank": rank,
        "spot_anchor_latitude": 35.7, "spot_anchor_longitude": 139.8, "latitude": 35.71, "longitude": 139.81,
        "is_approximate": approximate, "location_name": "Somewhere", "district_name": "Ward",
        "description": None, "alt_description": "a street at night",
        "photographer_name": "Ann", "photographer_url": "https://unsplash.com/@ann",
        "photo_url": "https://unsplash.com/photos/a-1", "image_url_small": "https://images.unsplash.com/a?w=400",
        "image_url_thumb": "https://images.unsplash.com/a?w=200", "color": "#000000", "width": 400, "height": 300,
        "time_of_day": "daylight", "is_temples_shrines": False, "is_streets": False,
        "is_nature_blossoms": False, "is_architecture": False, "is_people": False, "is_food": False,
    }
    return row | overrides


SQL_TYPES = {bool: "boolean", int: "integer", float: "double", str: "varchar", type(None): "varchar"}
BOUNDARIES = (
    '{"type":"FeatureCollection", "features":[{"type":"Feature","id":"tokyo",'
    '"properties":{"city_id":"tokyo","name_ja":"東京都","part_is_far_island":[false,true]},'
    '"geometry":{"type":"MultiPolygon","coordinates":[[[[139.6,35.5],[139.8,35.5],[139.8,35.7],[139.6,35.5]]],'
    '[[[139.5,33.5],[139.7,33.5],[139.7,33.7],[139.5,33.5]]]]}}]}\n'
).encode()


def write_db(path, photos):
    with duckdb.connect(str(path)) as connection:
        connection.execute("create schema core")
        connection.execute("create table core.cities (city_id varchar, name_en varchar, name_ja varchar, "
                           "center_latitude double, center_longitude double, pull_order integer)")
        connection.execute("insert into core.cities values (?, ?, ?, ?, ?, 1)", list(CITY.values()))
        columns = ", ".join(f"{name} {SQL_TYPES[type(value)]}" for name, value in photos[0].items())
        connection.execute(f"create table core.map_photos ({columns})")
        placeholders = ", ".join("?" * len(photos[0]))
        connection.executemany(f"insert into core.map_photos values ({placeholders})", [list(p.values()) for p in photos])


def test_export_copies_the_boundary_file_unchanged_and_keeps_the_boundary_out_of_the_json(tmp_path):
    db = tmp_path / "triplog.duckdb"
    write_db(db, [photo("a", False, 1)])
    source = tmp_path / "city_boundaries.geojson"
    source.write_bytes(BOUNDARIES)
    out = tmp_path / "page" / "data" / "shaded.json"
    export_shaded_data.main(["--db", str(db), "--out", str(out), "--boundaries", str(source)])
    assert (out.parent / "city_boundaries.geojson").read_bytes() == BOUNDARIES
    [city] = json.loads(out.read_text(encoding="utf-8"))["cities"]
    assert "boundary" not in city
    assert [p["id"] for p in city["photos"]] == ["a"]


def test_export_skips_the_copy_when_the_boundary_file_is_already_in_place(tmp_path):
    db = tmp_path / "triplog.duckdb"
    write_db(db, [photo("a", False, 1)])
    out = tmp_path / "page" / "data" / "shaded.json"
    out.parent.mkdir(parents=True)
    in_place = out.parent / "city_boundaries.geojson"
    in_place.write_bytes(BOUNDARIES)
    export_shaded_data.main(["--db", str(db), "--out", str(out), "--boundaries", str(in_place)])
    assert in_place.read_bytes() == BOUNDARIES
    assert out.exists()


def test_export_names_the_builder_when_the_boundary_file_is_missing(tmp_path, capsys):
    db = tmp_path / "triplog.duckdb"
    write_db(db, [photo("a", False, 1)])
    with pytest.raises(SystemExit):
        export_shaded_data.main(["--db", str(db), "--out", str(tmp_path / "shaded.json"),
                                 "--boundaries", str(tmp_path / "missing.geojson")])
    assert "build_city_boundaries.py" in capsys.readouterr().err


def test_pulled_and_tagged_photo_reaches_the_json(fourteen_city_db, tmp_path):
    from test_tags import pull_photos

    from triplog import tags

    pull_photos(fourteen_city_db, offset=20)
    tags.run(fourteen_city_db)
    boundaries = tmp_path / "boundaries" / "city_boundaries.geojson"
    web_script("build_city_boundaries").main(["--db", str(fourteen_city_db), "--out", str(boundaries)])
    out = tmp_path / "page" / "shaded.json"
    export_shaded_data.main(["--db", str(fourteen_city_db), "--out", str(out), "--boundaries", str(boundaries)])
    cities = json.loads(out.read_text(encoding="utf-8"))["cities"]
    features = json.loads((out.parent / "city_boundaries.geojson").read_text(encoding="utf-8"))["features"]
    assert len(cities) == 14
    assert [f["id"] for f in features] == [c["id"] for c in cities]
    kyoto = next(c for c in cities if c["id"] == "kyoto")
    by_id = {p["id"]: p for p in kyoto["photos"]}
    assert (by_id["p1"]["time"], by_id["p1"]["subjects"]) == ("night", ["temples"])
    assert (by_id["p2"]["time"], by_id["p2"]["subjects"]) == ("golden_hour", ["streets"])


def test_exact_photos_use_the_spot_anchor_and_approximate_photos_use_the_city_centre():
    photos = [photo("exact", False, 1), photo("rough", True, 2)]
    data = export_shaded_data.build([CITY], photos)
    by_id = {p["id"]: p for p in data["cities"][0]["photos"]}
    assert (by_id["exact"]["lng"], by_id["exact"]["lat"]) == (139.8, 35.7)
    assert (by_id["rough"]["lng"], by_id["rough"]["lat"]) == (139.76, 35.68)
    assert by_id["rough"]["approximate"] is True


def test_photos_are_ordered_by_city_rank():
    photos = [photo("b", False, 2), photo("a", False, 1), photo("other", False, 1, city_id="kyoto")]
    data = export_shaded_data.build([CITY], photos)
    assert [p["id"] for p in data["cities"][0]["photos"]] == ["a", "b"]


def test_tags_are_copied_from_the_columns():
    tagged = photo("a", False, 1, time_of_day="golden_hour", is_temples_shrines=True, is_food=True)
    untagged = photo("b", False, 2, time_of_day="night")
    data = export_shaded_data.build([CITY], [tagged, untagged])
    a, b = data["cities"][0]["photos"]
    assert (a["time"], a["subjects"]) == ("golden_hour", ["temples", "food"])
    assert (b["time"], b["subjects"]) == ("night", [])


def test_export_fails_clearly_on_a_database_without_the_tag_columns(tmp_path, capsys):
    db = tmp_path / "untagged.duckdb"
    with duckdb.connect(str(db)) as connection:
        connection.execute("create schema core")
        connection.execute("create table core.map_photos (photo_id varchar, is_streets boolean)")
    out = tmp_path / "out.json"
    boundaries = tmp_path / "city_boundaries.geojson"
    boundaries.write_bytes(BOUNDARIES)
    with pytest.raises(SystemExit) as exit_info:
        export_shaded_data.main(["--db", str(db), "--out", str(out), "--boundaries", str(boundaries)])
    assert exit_info.value.code != 0
    error = capsys.readouterr().err
    assert "time_of_day" in error and "is_temples_shrines" in error and "is_food" in error
    assert "is_streets" not in error.split("missing the photo tag columns:")[1]
    assert "needs a database with the photo tags" in error
    assert not out.exists()


def test_unsplash_links_carry_the_referral_parameters():
    data = export_shaded_data.build([CITY], [photo("a", False, 1)])
    record = data["cities"][0]["photos"][0]
    assert "utm_source=triplog" in record["photographerUrl"]
    assert "utm_source=triplog" in record["photoUrl"]


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not on PATH")
def test_filter_rule_in_the_page():
    script = f"""
import assert from "node:assert/strict";
import {{matchesFilters, visiblePhotos}} from {json.dumps(FILTER_MODULE.as_uri())};
const p = (time, subjects) => ({{time, subjects}});
const none = new Set();
assert.equal(matchesFilters(p("night", []), "all", none), true);
assert.equal(matchesFilters(p("night", []), "daylight", none), false);
assert.equal(matchesFilters(p("night", ["food"]), "night", new Set(["streets"])), false);
assert.equal(matchesFilters(p("night", ["food", "streets"]), "night", new Set(["streets", "people"])), true);
assert.equal(matchesFilters(p("night", []), "all", new Set(["people"])), false);
const city = {{photos: [p("daylight", ["food"]), p("night", ["streets"]), p("night", [])]}};
assert.equal(visiblePhotos(city, "night", none).length, 2);
assert.equal(visiblePhotos(city, "golden_hour", none).length, 0);
assert.equal(visiblePhotos(city, "all", new Set(["food", "streets"])).length, 2);
"""
    result = subprocess.run(["node", "--input-type=module", "-e", script], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
