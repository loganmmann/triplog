import json
import shutil
import subprocess
from pathlib import Path

import pytest

LANDING_JS = (Path(__file__).resolve().parents[1] / "web-shaded" / "home" / "js" / "landing.js").as_uri()


def call(function, cases):
    if shutil.which("node") is None:
        pytest.skip("node is not on PATH")
    script = (
        f'import {{{function}}} from "{LANDING_JS}";\n'
        f"console.log(JSON.stringify({json.dumps(cases)}.map(args => {function}(...args))));\n"
    )
    result = subprocess.run(["node", "--input-type=module"], input=script, capture_output=True, text=True, check=True)
    return json.loads(result.stdout)


def gap(tripsTop, scrollY=0, maxScroll=1000):
    return [{"tripsTop": tripsTop, "scrollY": scrollY, "maxScroll": maxScroll}]


def test_the_gap_is_how_far_the_page_still_has_to_scroll_to_put_the_section_at_the_top():
    assert call("landingGap", [gap(700), gap(0), gap(-120, scrollY=800), gap(300, scrollY=500)]) == [700, 0, -120, 300]


def test_the_gap_stops_at_the_end_of_the_page():
    assert call("landingGap", [gap(700, scrollY=600, maxScroll=1000), gap(700, scrollY=1000, maxScroll=1000)]) == [400, 0]


def test_the_gap_stops_at_the_top_of_the_page():
    assert call("landingGap", [gap(-900, scrollY=300)]) == [-300]


def test_a_page_that_does_not_scroll_has_no_gap():
    assert call("landingGap", [gap(650, scrollY=0, maxScroll=0)]) == [0]


def test_only_a_fresh_visit_with_the_trips_hash_lands_on_the_trips():
    cases = [["#my-trips", "navigate"], ["#my-trips", "reload"], ["#my-trips", "back_forward"], ["#other", "navigate"], ["", "navigate"], ["#my-trips", None]]
    assert call("wantsLanding", cases) == [True, False, False, False, False, False]


def test_a_click_on_the_link_before_the_trips_load_still_lands_unless_the_user_then_scrolls():
    if shutil.which("node") is None:
        pytest.skip("node is not on PATH")
    script = f"""
import {{armEarlyClick}} from "{LANDING_JS}";
const run = events => {{
  const link = new EventTarget(), input = new EventTarget();
  const armed = armEarlyClick(link, input);
  for (const [target, type] of events) (target === "link" ? link : input).dispatchEvent(new Event(type));
  return armed();
}};
console.log(JSON.stringify([
  run([]),
  run([["input", "pointerdown"], ["link", "click"]]),
  run([["input", "keydown"], ["link", "click"]]),
  run([["input", "pointerdown"], ["link", "click"], ["input", "wheel"]]),
  run([["link", "click"], ["input", "wheel"], ["input", "pointerdown"], ["link", "click"]]),
]));
"""
    result = subprocess.run(["node", "--input-type=module"], input=script, capture_output=True, text=True, check=True)
    assert json.loads(result.stdout) == [False, True, True, False, True]
