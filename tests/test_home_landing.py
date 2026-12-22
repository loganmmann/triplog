import json
import shutil
import subprocess
from pathlib import Path

import pytest

LANDING_JS_PATH = Path(__file__).resolve().parents[1] / "web-shaded" / "home" / "js" / "landing.js"
LANDING_JS = LANDING_JS_PATH.as_uri()


def run_node(script):
    if shutil.which("node") is None:
        pytest.skip("node is not on PATH")
    result = subprocess.run(["node", "--input-type=module"], input=script, capture_output=True, text=True, check=True)
    return json.loads(result.stdout)


def call(function, cases):
    return run_node(
        f'import {{{function}}} from "{LANDING_JS}";\n'
        f"console.log(JSON.stringify({json.dumps(cases)}.map(args => {function}(...args))));\n"
    )


def gap(tripsTop, scrollY=0, maxScroll=1000, offset=0):
    return [{"tripsTop": tripsTop, "scrollY": scrollY, "maxScroll": maxScroll, "offset": offset}]


def test_the_gap_is_how_far_the_page_still_has_to_scroll_to_put_the_section_at_the_top():
    assert call("landingGap", [gap(700), gap(0), gap(-120, scrollY=800), gap(300, scrollY=500)]) == [700, 0, -120, 300]


def test_the_gap_leaves_the_offset_below_the_top_of_the_window_for_the_bar():
    assert call("landingGap", [gap(700, offset=72), gap(72, offset=72), gap(0, scrollY=500, offset=72), gap(-120, scrollY=800, offset=72)]) == [628, 0, -72, -192]


def test_the_offset_is_the_height_of_the_top_bar():
    text = (LANDING_JS_PATH).read_text(encoding="utf-8")
    assert "BAR_HEIGHT = 72" in text and "offset: BAR_HEIGHT" in text


def test_the_gap_stops_at_the_end_of_the_page():
    assert call("landingGap", [gap(700, scrollY=600, maxScroll=1000), gap(700, scrollY=1000, maxScroll=1000)]) == [400, 0]


def test_the_gap_stops_at_the_top_of_the_page():
    assert call("landingGap", [gap(-900, scrollY=300)]) == [-300]


def test_an_offset_past_the_top_of_the_page_stops_at_the_top():
    assert call("landingGap", [gap(50, scrollY=0, offset=72)]) == [0]


def test_a_page_that_does_not_scroll_has_no_gap():
    assert call("landingGap", [gap(650, scrollY=0, maxScroll=0)]) == [0]


def test_only_a_fresh_visit_with_the_trips_hash_lands_on_the_trips():
    cases = [["#my-trips", "navigate"], ["#my-trips", "reload"], ["#my-trips", "back_forward"], ["#other", "navigate"], ["", "navigate"], ["#my-trips", None]]
    assert call("wantsLanding", cases) == [True, False, False, False, False, False]


def test_the_landing_target_is_the_last_link_clicked_unless_the_user_then_scrolls_or_presses_a_key():
    script = f"""
import {{trackLandingIntent}} from "{LANDING_JS}";
const run = (events, initial = null) => {{
  const work = new EventTarget(), trip = new EventTarget(), input = new EventTarget();
  const target = trackLandingIntent({{targets: [[work, "work"], [trip, "trip"]], initial, input}});
  const links = {{work, trip}};
  for (const [name, type] of events) (links[name] ?? input).dispatchEvent(new Event(type));
  return target();
}};
console.log(JSON.stringify([
  run([]),
  run([["work", "click"]]),
  run([["trip", "click"]]),
  run([["input", "pointerdown"], ["trip", "click"]]),
  run([["input", "keydown"], ["work", "click"]]),
  run([["work", "click"], ["input", "wheel"]]),
  run([["work", "click"], ["input", "wheel"], ["input", "pointerdown"], ["trip", "click"]]),
  run([], "work"),
  run([["input", "wheel"]], "work"),
  run([["input", "touchstart"]], "work"),
  run([["input", "pointerdown"], ["trip", "click"]], "work"),
]));
"""
    assert run_node(script) == [None, "work", "trip", "trip", "work", None, "trip", "work", None, None, "trip"]
