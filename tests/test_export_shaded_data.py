import importlib.util
import json
import shutil
import subprocess
from pathlib import Path

import duckdb
import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "web-shaded" / "export_shaded_data.py"
spec = importlib.util.spec_from_file_location("export_shaded_data", SCRIPT)
export_shaded_data = importlib.util.module_from_spec(spec)
spec.loader.exec_module(export_shaded_data)

CITY = {
    "city_id": "tokyo", "name_en": "Tokyo", "name_ja": "東京都",
    "center_latitude": 35.68, "center_longitude": 139.76,
}


def square(lng, lat, size=0.2):
    return [[[lng, lat], [lng + size, lat], [lng + size, lat + size], [lng, lat + size], [lng, lat]]]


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


def city_row(polygons):
    boundary = {"type": "MultiPolygon", "coordinates": polygons}
    return CITY | {"boundary_geojson": json.dumps(boundary)}


def test_islands_far_from_the_centre_are_left_out_of_the_drawing():
    mainland, island = square(139.6, 35.5), square(139.5, 33.5)
    data = export_shaded_data.build([city_row([mainland, island])], [])
    assert len(data["cities"][0]["boundary"]) == 1
    assert data["cities"][0]["boundary"][0][0][0] == [139.6, 35.5]


def test_exact_photos_use_the_spot_anchor_and_approximate_photos_use_the_city_centre():
    photos = [photo("exact", False, 1), photo("rough", True, 2)]
    data = export_shaded_data.build([city_row([square(139.6, 35.5)])], photos)
    by_id = {p["id"]: p for p in data["cities"][0]["photos"]}
    assert (by_id["exact"]["lng"], by_id["exact"]["lat"]) == (139.8, 35.7)
    assert (by_id["rough"]["lng"], by_id["rough"]["lat"]) == (139.76, 35.68)
    assert by_id["rough"]["approximate"] is True


def test_photos_are_ordered_by_city_rank():
    photos = [photo("b", False, 2), photo("a", False, 1), photo("other", False, 1, city_id="kyoto")]
    data = export_shaded_data.build([city_row([square(139.6, 35.5)])], photos)
    assert [p["id"] for p in data["cities"][0]["photos"]] == ["a", "b"]


def test_tags_are_copied_from_the_columns():
    tagged = photo("a", False, 1, time_of_day="golden_hour", is_temples_shrines=True, is_food=True)
    untagged = photo("b", False, 2, time_of_day="night")
    data = export_shaded_data.build([city_row([square(139.6, 35.5)])], [tagged, untagged])
    a, b = data["cities"][0]["photos"]
    assert (a["time"], a["subjects"]) == ("golden_hour", ["temples", "food"])
    assert (b["time"], b["subjects"]) == ("night", [])


def test_export_fails_clearly_on_a_database_without_the_tag_columns(tmp_path, capsys):
    db = tmp_path / "untagged.duckdb"
    with duckdb.connect(str(db)) as connection:
        connection.execute("create schema core")
        connection.execute("create table core.map_photos (photo_id varchar, is_streets boolean)")
    out = tmp_path / "out.json"
    with pytest.raises(SystemExit) as exit_info:
        export_shaded_data.main(["--db", str(db), "--out", str(out)])
    assert exit_info.value.code != 0
    error = capsys.readouterr().err
    assert "time_of_day" in error and "is_temples_shrines" in error and "is_food" in error
    assert "is_streets" not in error.split("missing the photo tag columns:")[1]
    assert "needs a database with the photo tags" in error
    assert not out.exists()


def test_unsplash_links_carry_the_referral_parameters():
    data = export_shaded_data.build([city_row([square(139.6, 35.5)])], [photo("a", False, 1)])
    record = data["cities"][0]["photos"][0]
    assert "utm_source=triplog" in record["photographerUrl"]
    assert "utm_source=triplog" in record["photoUrl"]


FILTER_MODULE = Path(__file__).resolve().parents[1] / "web-shaded" / "js" / "filter.js"


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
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
