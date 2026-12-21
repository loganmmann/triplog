import json
import shutil
import subprocess
from pathlib import Path

import pytest

COLORS_JS = (Path(__file__).resolve().parents[1] / "web-shaded" / "js" / "colors.js").as_uri()

PALETTE = [
    ("Raspberry", "#e0457b"), ("Coral", "#f2664f"), ("Tangerine", "#f28c28"), ("Marigold", "#e9b21c"),
    ("Emerald", "#2fa35a"), ("Teal", "#1aa39a"), ("Azure", "#2e9bd6"), ("Blue", "#3f6fd8"),
    ("Violet", "#7a55d6"), ("Orchid", "#b44fc4"), ("Magenta", "#d6339a"),
]
HEX = dict(PALETTE)
CURRENT = {"kyoto": HEX["Violet"], "osaka": HEX["Tangerine"], "tokyo": HEX["Raspberry"]}


def node(expression):
    if shutil.which("node") is None:
        pytest.skip("node is not on PATH")
    script = f'import * as colors from "{COLORS_JS}";\nconsole.log(JSON.stringify({expression}));\n'
    result = subprocess.run(["node", "--input-type=module"], input=script, capture_output=True, text=True, check=True)
    return json.loads(result.stdout)


def square(west, south, size=1.0):
    east, north = west + size, south + size
    return {"type": "Polygon", "coordinates": [[[west, south], [east, south], [east, north], [west, north], [west, south]]]}


def feature(city_id, geometry):
    return {"type": "Feature", "properties": {"city_id": city_id}, "geometry": geometry}


def new_city_call(boundary, features, assigned):
    return f"colors.colorForNewCity({json.dumps(boundary)}, {json.dumps(features)}, {json.dumps(assigned)})"


def color_for_new_city(boundary, features, assigned):
    return node(new_city_call(boundary, features, assigned))


CURRENT_CITIES = [feature("kyoto", square(10, 0)), feature("osaka", square(10, 2)), feature("tokyo", square(20, 0))]


def test_the_palette_has_the_eleven_approved_colors_in_cycle_order():
    assert node("colors.PALETTE") == [{"name": name, "hex": hex_color} for name, hex_color in PALETTE]


def test_the_current_cities_keep_the_approved_colors():
    assert node("colors.CITY_COLORS") == CURRENT


def test_a_city_far_from_every_city_gets_orchid_the_color_after_violet():
    assert color_for_new_city(square(40, 40), CURRENT_CITIES, CURRENT) == HEX["Orchid"]


def test_a_city_touching_kyoto_skips_orchid_as_too_close_to_violet():
    assert color_for_new_city(square(11, 0.25, 0.5), CURRENT_CITIES, CURRENT) == HEX["Magenta"]


@pytest.mark.parametrize(("gap", "expected"), [(0, "Raspberry"), (0.005, "Raspberry"), (0.05, "Magenta")])
def test_a_city_near_an_orchid_city_skips_magenta_as_too_close_to_orchid(gap, expected):
    assigned = CURRENT | {"nara": HEX["Orchid"]}
    cities = CURRENT_CITIES + [feature("nara", square(30.5, 0.25, 0.5))]
    assert color_for_new_city(square(31 + gap, 0), cities, assigned) == HEX[expected]


def test_coral_is_too_close_to_raspberry_once_both_are_blended_over_land():
    tokyo = [feature("tokyo", square(20, 0))]
    assert color_for_new_city(square(21, 0), tokyo, {"tokyo": HEX["Raspberry"]}) == HEX["Tangerine"]


def test_a_city_whose_neighbors_use_every_color_raises_an_error():
    neighbors = [feature(name, square(0, 0)) for name, _ in PALETTE]
    call = new_city_call(square(1, 0), neighbors, HEX)
    assert node(f"(() => {{ try {{ {call}; return null; }} catch (error) {{ return error.constructor.name; }} }})()") == "Error"
