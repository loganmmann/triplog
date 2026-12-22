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


def run_node(script):
    if shutil.which("node") is None:
        pytest.skip("node is not on PATH")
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


def test_the_scroll_padding_matches_the_bar_height_so_focus_and_anchors_stop_below_the_bar():
    css = (HOME / "home.css").read_text(encoding="utf-8")
    assert "html{scroll-padding-top:72px}" in css
    assert "scroll-margin" not in css
    assert "height:72px" in css


def test_the_tab_stop_that_follows_a_bar_click_shows_no_focus_ring():
    css = (HOME / "home.css").read_text(encoding="utf-8")
    assert '[tabindex="-1"]:focus-visible{outline:none}' in css


def test_a_bar_click_moves_the_keyboard_start_point_to_the_section_it_scrolls_to():
    script = f"""
import {{initNav}} from "{HOME.as_uri()}/js/nav.js";
const target = () => {{
  const t = new EventTarget();
  t.tabIndex = 0;
  t.focused = null;
  t.focus = options => {{ t.focused = options; }};
  t.getBoundingClientRect = () => ({{top: 0, bottom: 0, left: 0, width: 0}});
  t.getClientRects = () => [];
  t.offsetHeight = 100;
  t.classList = {{toggle() {{}}}};
  t.setAttribute = t.removeAttribute = () => {{}};
  t.style = {{}};
  return t;
}};
globalThis.matchMedia = () => ({{matches: true}});
globalThis.ResizeObserver = class {{ observe() {{}} }};
globalThis.requestAnimationFrame = () => 0;
globalThis.addEventListener = () => {{}};
globalThis.document = {{body: target()}};
globalThis.window = {{scrollY: 0, innerHeight: 800, scrollTo() {{}}}};
const [cover, work, trip, name, bar, line, cv, gallery, hero] = Array.from({{length: 9}}, target);
bar.querySelector = sel => (sel === ".ind" ? line : name);
initNav({{bar, links: {{cover: cv, work, trip}}, cover, gallery, hero}});
const out = [];
for (const [link, section] of [[work, gallery], [trip, hero], [cv, cover], [name, cover]]) {{
  link.dispatchEvent(Object.assign(new Event("click"), {{preventDefault() {{}}}}));
  out.push([section.tabIndex, section.focused]);
}}
console.log(JSON.stringify(out));
"""
    assert run_node(script) == [[-1, {"preventScroll": True}]] * 4
