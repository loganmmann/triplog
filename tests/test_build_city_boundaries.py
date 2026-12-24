import json

import pytest
from conftest import web_script

from triplog.db import connect

build_city_boundaries = web_script("build_city_boundaries")


def build(db, out):
    build_city_boundaries.main(["--db", str(db), "--out", str(out)])
    return json.loads(out.read_text(encoding="utf-8"))


def snapshot(db):
    with connect(db, read_only=True) as connection:
        return (
            connection.execute("select city_id, center_latitude, center_longitude, ST_AsText(boundary) "
                               "from core.cities order by city_id").fetchall(),
            connection.execute("select count(*) from raw.api_responses").fetchone(),
            connection.execute("select count(*) from ops.api_requests").fetchone(),
        )


def test_the_file_has_14_features_in_pull_order(fourteen_city_db, tmp_path):
    data = build(fourteen_city_db, tmp_path / "city_boundaries.geojson")
    with connect(fourteen_city_db, read_only=True) as connection:
        pull_order = [r[0] for r in connection.execute("select city_id from core.cities order by pull_order, city_id").fetchall()]
    assert len(pull_order) == 14
    assert [f["id"] for f in data["features"]] == pull_order
    assert list(data) == ["type", "coordinate_order", "far_island_rule", "features"]
    assert {f["geometry"]["type"] for f in data["features"]} == {"MultiPolygon"}


def test_tokyo_has_14_far_islands_among_19_parts_and_no_other_city_has_any(fourteen_city_db, tmp_path):
    data = build(fourteen_city_db, tmp_path / "city_boundaries.geojson")
    far = {f["id"]: (f["properties"]["part_count"], f["properties"]["far_island_part_count"]) for f in data["features"]}
    assert far["tokyo"] == (19, 14)
    assert {city: count for city, (_, count) in far.items() if city != "tokyo"} == {city: 0 for city in far if city != "tokyo"}


def test_a_city_without_a_boundary_stops_the_build_and_writes_no_file(fourteen_city_db, tmp_path, capsys):
    with connect(fourteen_city_db) as connection:
        connection.execute("update core.cities set boundary = null where city_id in ('nara', 'naha')")
    out = tmp_path / "data" / "city_boundaries.geojson"
    with pytest.raises(SystemExit) as exit_info:
        build_city_boundaries.main(["--db", str(fourteen_city_db), "--out", str(out)])
    assert exit_info.value.code == 1
    error = capsys.readouterr().err
    assert "naha" in error and "nara" in error
    assert "uv run python -m triplog.boundaries --missing-only" in error
    assert not out.exists() and not out.parent.exists()


def test_a_build_leaves_the_database_rows_unchanged(fourteen_city_db, tmp_path):
    before = snapshot(fourteen_city_db)
    build(fourteen_city_db, tmp_path / "city_boundaries.geojson")
    assert snapshot(fourteen_city_db) == before
