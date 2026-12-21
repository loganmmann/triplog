import json
import shutil
import subprocess
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[1] / "web-shaded"
GEO_JS = (WEB / "js" / "geo.js").as_uri()
HACHIJOJIMA = [139.79, 33.11]


def node(expression):
    if shutil.which("node") is None:
        pytest.skip("node is not on PATH")
    script = f'import {{contains}} from "{GEO_JS}";\nconsole.log(JSON.stringify({expression}));\n'
    result = subprocess.run(["node", "--input-type=module"], input=script, capture_output=True, text=True, check=True)
    return json.loads(result.stdout)


def contains(geometry, point):
    return node(f"contains({json.dumps(geometry)}, {json.dumps(point)})")


def ring(west, south, size):
    east, north = west + size, south + size
    return [[west, south], [east, south], [east, north], [west, north], [west, south]]


def load(name):
    return json.loads((WEB / "data" / name).read_text())


SQUARE = {"type": "Polygon", "coordinates": [ring(0, 0, 4)]}
SQUARE_WITH_HOLE = {"type": "Polygon", "coordinates": [ring(0, 0, 4), ring(1, 1, 2)]}
TWO_SQUARES = {"type": "MultiPolygon", "coordinates": [[ring(0, 0, 1)], [ring(10, 10, 1)]]}


@pytest.mark.parametrize(("point", "expected"), [([2, 2], True), ([5, 2], False), ([2, -1], False)])
def test_a_square_contains_only_the_points_inside_it(point, expected):
    assert contains(SQUARE, point) is expected


@pytest.mark.parametrize(("point", "expected"), [([2, 2], False), ([0.5, 0.5], True)])
def test_a_point_in_a_hole_is_outside_the_polygon(point, expected):
    assert contains(SQUARE_WITH_HOLE, point) is expected


@pytest.mark.parametrize(("point", "expected"), [([10.5, 10.5], True), ([5, 5], False)])
def test_a_multipolygon_contains_points_in_its_second_part(point, expected):
    assert contains(TWO_SQUARES, point) is expected


def test_each_city_center_is_inside_its_own_boundary_and_no_other():
    features = load("city_boundaries.geojson")["features"]
    cities = load("shaded.json")["cities"]
    centers = [city["center"] for city in cities]
    found = node(
        f"((features, centers) => centers.map(center => features"
        f".filter(f => contains(f.geometry, center)).map(f => f.properties.city_id)))"
        f"({json.dumps(features)}, {json.dumps(centers)})"
    )
    assert found == [[city["id"]] for city in cities]


def test_tokyo_contains_a_point_on_its_far_island_hachijojima():
    tokyo = next(f for f in load("city_boundaries.geojson")["features"] if f["properties"]["city_id"] == "tokyo")
    assert contains(tokyo["geometry"], HACHIJOJIMA) is True
