import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

HOME = Path(__file__).resolve().parents[1] / "web-shaded" / "home"
NAV_JS = (HOME / "js" / "nav.js").as_uri()


def call(function, cases):
    if shutil.which("node") is None:
        pytest.skip("node is not on PATH")
    script = (
        f'import {{{function}}} from "{NAV_JS}";\n'
        f"console.log(JSON.stringify({json.dumps(cases)}.map({function})));\n"
    )
    result = subprocess.run(["node", "--input-type=module"], input=script, capture_output=True, text=True, check=True)
    return json.loads(result.stdout)


def state(scrollY=0, heroTop=2000, coverHeight=900, viewport=900):
    return {"scrollY": scrollY, "heroTop": heroTop, "coverHeight": coverHeight, "viewport": viewport}


def test_the_cover_is_active_until_the_page_is_half_a_cover_down():
    assert call("activeSection", [state(0), state(449), state(450)]) == ["cover", "cover", "work"]


def test_trip_log_is_active_once_its_top_is_above_45_percent_of_the_window():
    assert call("activeSection", [state(900, heroTop=405), state(900, heroTop=404), state(900, heroTop=72)]) == ["work", "trip", "trip"]


def test_the_trip_line_follows_the_window_height():
    assert call("activeSection", [state(900, heroTop=270, viewport=600), state(900, heroTop=269, viewport=600)]) == ["work", "trip"]


def test_the_bar_turns_solid_80_px_before_the_cover_ends():
    assert call("isSolid", [state(820), state(821), state(0)]) == [False, True, False]


def test_top_bar_items_exist_in_the_home_page():
    page = (HOME / "index.html").read_text(encoding="utf-8")
    for item in ("nm", "tl", "ind"):
        assert f'class="{item}"' in page or f'class="{item} ' in page, item
    for id_ in ("navCover", "navWork", "navTrip", "theme"):
        assert f'id="{id_}"' in page, id_
    assert page.count('aria-current="page"') == 1
    assert len(re.findall(r'<a class="extra" href="#">', page)) == 2


def test_scroll_margin_matches_the_bar_height():
    css = (HOME / "home.css").read_text(encoding="utf-8")
    assert css.count("scroll-margin-top:72px") == 2
    assert "height:72px" in css
