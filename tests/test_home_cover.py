import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

COVER = Path(__file__).resolve().parents[1] / "web-shaded" / "home" / "cover"
COVER_JS = (COVER.parent / "js" / "cover.js").as_uri()
POSITION = re.compile(r"^\d{1,3}% \d{1,3}%$")


def slides():
    return json.loads((COVER / "slides.json").read_text(encoding="utf-8"))


def parse(cases):
    if shutil.which("node") is None:
        pytest.skip("node is not on PATH")
    script = (
        f'import {{parseSlides}} from "{COVER_JS}";\n'
        f"const run = list => {{ try {{ return parseSlides(list); }} catch (e) {{ return e.message; }} }};\n"
        f"console.log(JSON.stringify({json.dumps(cases)}.map(run)));\n"
    )
    result = subprocess.run(["node", "--input-type=module"], input=script, capture_output=True, text=True, check=True)
    return json.loads(result.stdout)


def run_node(script):
    if shutil.which("node") is None:
        pytest.skip("node is not on PATH")
    result = subprocess.run(["node", "--input-type=module"], input=script, capture_output=True, text=True, check=True)
    return json.loads(result.stdout)


def test_slides_json_is_a_list_of_slides():
    found = slides()
    assert isinstance(found, list) and found
    for slide in found:
        assert set(slide) <= {"photo", "location", "position"}
        assert isinstance(slide["photo"], str) and slide["photo"].strip()
        assert isinstance(slide["location"], str) and slide["location"].strip()
        assert POSITION.match(slide.get("position", "50% 50%")), slide


def test_every_slide_photo_exists():
    for slide in slides():
        assert (COVER / "photos" / slide["photo"]).is_file(), slide["photo"]


def test_the_cover_shows_the_five_slides_in_order():
    assert [(s["photo"], s["location"], s.get("position", "50% 50%")) for s in slides()] == [
        ("deathvalley-cave.jpg", "Death Valley, California", "50% 40%"),
        ("hawaii-tree-wide.jpg", "Hawaii", "50% 50%"),
        ("deathvalley-milkyway.jpg", "Death Valley, California", "50% 50%"),
        ("indonesia-treehouse.jpg", "Indonesia", "50% 50%"),
        ("indonesia-whaleshark.jpg", "Indonesia", "50% 50%"),
    ]


def test_the_page_accepts_the_shipped_file_and_fills_in_the_default_position():
    assert parse([slides(), [{"photo": "a.jpg", "location": "Here"}]]) == [
        [{"photo": s["photo"], "location": s["location"], "position": s.get("position", "50% 50%")} for s in slides()],
        [{"photo": "a.jpg", "location": "Here", "position": "50% 50%"}],
    ]


def test_the_page_rejects_a_bad_file_with_a_clear_message():
    results = parse([
        {},
        [],
        [{"photo": "a.jpg"}],
        [{"photo": "", "location": "Here"}],
        [{"photo": "a.jpg", "location": "Here", "position": "centre"}],
    ])
    assert results == [
        "The file must hold a list of slides.",
        "The file has no slides.",
        'Slide 1 needs text in "location".',
        'Slide 1 needs text in "photo".',
        'Slide 1 has the position "centre". Use a position like "50% 40%".',
    ]


def test_with_reduced_motion_the_label_is_visible_even_after_a_fade_was_started():
    script = f"""
import {{initCover}} from "{COVER_JS}";
const stub = () => ({{style: {{}}, classList: {{toggle() {{}}}}, setAttribute() {{}}, removeAttribute() {{}}, replaceChildren() {{}}, addEventListener(type, fn) {{ this[type] = fn; }}}});
const label = stub(), track = stub(), dots = stub(), left = stub(), right = stub();
const cover = {{querySelector: sel => ({{".track": track, ".loc": label, ".dots": dots, ".arr.l": left, ".arr.r": right}})[sel], querySelectorAll: () => [left, right]}};
const motion = {{matches: false}};
globalThis.matchMedia = () => motion;
globalThis.document = {{createElement: stub}};
const timers = [];
globalThis.setTimeout = fn => timers.push(fn);
globalThis.clearTimeout = () => {{}};
globalThis.setInterval = () => 0;
globalThis.clearInterval = () => {{}};
const slides = [["a", "One"], ["b", "Two"], ["c", "Three"]].map(([photo, location]) => ({{photo, location}}));
initCover({{cover, slides, photosUrl: ""}});
right.click();
const fading = label.style.opacity;
motion.matches = true;
right.click();
console.log(JSON.stringify([fading, label.style.opacity, label.textContent]));
"""
    assert run_node(script) == [0, 1, "Three"]
