import json
import shutil
import subprocess
from pathlib import Path

import pytest

HOME = Path(__file__).resolve().parents[1] / "web-shaded" / "home"
COLUMNS_JS = (HOME / "js" / "columns.js").as_uri()
MOCKUP_COLUMNS = [
    ["Japan", "2024 Solar Eclipse", "NYC"],
    ["Indonesia", "San Diego", "Arizona"],
    ["Hawaii", "Death Valley", "Paris"],
]


def spread(items, count):
    if shutil.which("node") is None:
        pytest.skip("node is not on PATH")
    script = f'import {{columns}} from "{COLUMNS_JS}";\nconsole.log(JSON.stringify(columns({json.dumps(items)}, {count})));\n'
    result = subprocess.run(["node", "--input-type=module"], input=script, capture_output=True, text=True, check=True)
    return json.loads(result.stdout)


def trip_titles():
    return [trip["title"] for trip in json.loads((HOME / "trips" / "trips.json").read_text(encoding="utf-8"))]


def test_the_nine_trips_fill_three_columns_as_in_the_mockup():
    assert spread(trip_titles(), 3) == MOCKUP_COLUMNS


def test_a_tenth_trip_lands_at_the_bottom_of_the_left_column():
    left, middle, right = spread(trip_titles() + ["Iceland"], 3)
    assert left == MOCKUP_COLUMNS[0] + ["Iceland"]
    assert [middle, right] == MOCKUP_COLUMNS[1:]


def test_fewer_columns_keep_the_file_order_across_the_rows():
    assert spread(["a", "b", "c", "d", "e"], 2) == [["a", "c", "e"], ["b", "d"]]
    assert spread(["a", "b", "c"], 1) == [["a", "b", "c"]]
