import json
import shutil
import subprocess
from pathlib import Path

import pytest

HOME = Path(__file__).resolve().parents[1] / "web-shaded" / "home"
SIDEBAR_JS = (HOME / "js" / "sidebar.js").as_uri()


def on_trips(cases):
    if shutil.which("node") is None:
        pytest.skip("node is not on PATH")
    script = (
        f'import {{viewingTrips}} from "{SIDEBAR_JS}";\n'
        f"console.log(JSON.stringify({json.dumps(cases)}.map(viewingTrips)));\n"
    )
    result = subprocess.run(["node", "--input-type=module"], input=script, capture_output=True, text=True, check=True)
    return json.loads(result.stdout)


def state(tripsTop, viewport=900, scrollY=0, pageHeight=3000):
    return {"tripsTop": tripsTop, "viewport": viewport, "scrollY": scrollY, "pageHeight": pageHeight}


def test_trip_log_is_highlighted_until_the_section_passes_the_line():
    assert on_trips([state(700), state(451), state(450), state(0), state(-500)]) == [False, False, True, True, True]


def test_the_line_is_halfway_down_a_short_window():
    assert on_trips([state(384, viewport=768), state(385, viewport=768)]) == [True, False]


def test_the_line_stops_at_450_px_in_a_tall_window():
    assert on_trips([state(451, viewport=2160, pageHeight=2160), state(450, viewport=2160, pageHeight=2160)]) == [False, True]


def test_the_bottom_of_a_scrollable_page_highlights_my_work_even_when_the_section_is_below_the_line():
    short = state(500, viewport=900, scrollY=100, pageHeight=1000)
    assert on_trips([short, {**short, "scrollY": 98}, {**short, "scrollY": 97}]) == [True, True, False]


def test_a_page_that_does_not_scroll_stays_on_trip_log_at_the_top():
    assert on_trips([state(700, viewport=900, scrollY=0, pageHeight=900)]) == [False]


def test_sidebar_items_exist_in_the_home_page():
    page = (HOME / "index.html").read_text(encoding="utf-8")
    assert 'id="navTop"' in page and 'id="navWork"' in page
    assert page.count("aria-current") == 1
