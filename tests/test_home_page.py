import json
import re
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit

import pytest

SHADED = Path(__file__).resolve().parents[1] / "web-shaded"
HOME = SHADED / "home"
MAP_PAGE = SHADED / "index.html"
APP_JS = SHADED / "js" / "app.js"
EXPORT_SCRIPT = SHADED / "export_shaded_data.py"

IMPORT = re.compile(r"""(?:import|from)\s*["'](\.[^"']+)["']""")
DATA_PATH = re.compile(r"""["'](data/[\w./-]+)["']""")


class Refs(HTMLParser):
    def __init__(self):
        super().__init__()
        self.found = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        for name in ("href", "src"):
            if name in attrs:
                self.found.append((tag, attrs[name]))


def refs(page):
    parser = Refs()
    parser.feed(page.read_text(encoding="utf-8"))
    return parser.found


def target(page, url):
    return (page.parent / urlsplit(url).path).resolve()


def is_relative(url):
    parts = urlsplit(url)
    return not parts.scheme and not parts.netloc and not url.startswith("/")


def local_assets(page):
    return [url for tag, url in refs(page) if tag in ("link", "script", "img") and is_relative(url)]


def iframe_src():
    iframes = [url for tag, url in refs(HOME / "index.html") if tag == "iframe"]
    assert len(iframes) == 1
    return iframes[0]


def start_planning_href():
    match = re.search(r'<a\b[^>]*href="([^"]+)"[^>]*>\s*Start planning', (HOME / "index.html").read_text(encoding="utf-8"))
    assert match, "Start planning link not found"
    return match.group(1)


def test_iframe_points_at_the_map_in_embed_mode():
    url = iframe_src()
    assert is_relative(url)
    assert urlsplit(url).query == "embed"
    assert target(HOME / "index.html", url) == MAP_PAGE.resolve()


def test_start_planning_opens_the_map():
    url = start_planning_href()
    assert is_relative(url)
    assert target(HOME / "index.html", url) == MAP_PAGE.resolve()
    assert MAP_PAGE.is_file()


def test_home_page_assets_exist():
    page = HOME / "index.html"
    found = local_assets(page)
    assert "home.css" in found and "js/home.js" in found
    for url in found:
        assert target(page, url).is_file(), url


def test_home_page_modules_exist():
    seen, queue = set(), [HOME / "js" / "home.js"]
    while queue:
        module = queue.pop()
        if module in seen:
            continue
        assert module.is_file(), module
        seen.add(module)
        for url in IMPORT.findall(module.read_text(encoding="utf-8")):
            queue.append((module.parent / url).resolve())
    assert {path.name for path in seen} >= {"home.js", "theme.js", "trips.js", "columns.js", "cover.js", "nav.js", "landing.js"}


def test_trips_json_and_photos_exist():
    trips_json = HOME / "trips" / "trips.json"
    assert trips_json.is_file()
    for trip in json.loads(trips_json.read_text(encoding="utf-8")):
        assert (HOME / "trips" / "photos" / trip["photo"]).is_file(), trip["photo"]


def test_home_js_reads_trips_from_the_trips_folder():
    text = (HOME / "js" / "home.js").read_text(encoding="utf-8")
    assert 'TRIPS_URL = "trips/trips.json"' in text
    assert 'PHOTOS = "trips/photos/"' in text


def test_map_page_assets_resolve_from_web_shaded():
    found = local_assets(MAP_PAGE)
    assert "shaded.css" in found and "js/app.js" in found
    assert any(url.startswith("vendor/") and url.endswith(".js") for url in found)
    assert any(url.startswith("vendor/") and url.endswith(".css") for url in found)
    for url in found:
        assert target(MAP_PAGE, url).is_file(), url


def test_map_modules_resolve():
    for module in sorted((SHADED / "js").glob("*.js")):
        for url in IMPORT.findall(module.read_text(encoding="utf-8")):
            assert (module.parent / url).resolve().is_file(), (module.name, url)


def test_map_data_paths_are_relative_to_web_shaded_and_generated_by_the_export_script():
    paths = DATA_PATH.findall(APP_JS.read_text(encoding="utf-8"))
    assert paths, "app.js names no data files"
    assert EXPORT_SCRIPT.is_file()
    assert all(is_relative(path) for path in paths)
    data_dir = SHADED / "data"
    if data_dir.is_dir():
        for path in paths:
            assert (SHADED / path).is_file(), path


def sidebar_href(label):
    page = MAP_PAGE.read_text(encoding="utf-8")
    match = re.search(rf'<a\b[^>]*href="([^"]+)"[^>]*>\s*{label}\s*</a>', page)
    assert match, f"{label} link not found"
    return match.group(1)


@pytest.mark.parametrize("label, fragment", [("LOGAN MANN", ""), ("My Work", "#my-trips")])
def test_map_sidebar_links_go_to_the_home_page(label, fragment):
    url = sidebar_href(label)
    assert is_relative(url)
    assert url == f"home/index.html{fragment}"
    assert target(MAP_PAGE, url) == (HOME / "index.html").resolve()


def test_my_work_is_a_link_inside_the_heading():
    assert re.search(r'<h2 class="rank"><a href="home/index.html#my-trips">My Work</a></h2>', MAP_PAGE.read_text(encoding="utf-8"))


def test_home_top_bar_links_reach_the_sections():
    page = (HOME / "index.html").read_text(encoding="utf-8")
    assert re.search(r'<a id="navWork" href="#my-trips">My Work</a>', page)
    assert re.search(r'<a id="navTrip" href="#trip-log">Trip Log</a>', page)
    assert re.search(r'<section class="trips" id="my-trips"', page)
    assert re.search(r'<div class="hero" id="trip-log"', page)
    assert page.count('id="my-trips"') == 1 and page.count('id="trip-log"') == 1


def test_home_page_has_no_sidebar():
    page = (HOME / "index.html").read_text(encoding="utf-8")
    assert 'class="site"' not in page
    assert not (HOME / "js" / "sidebar.js").exists()


def test_smooth_scrolling_is_off_for_reduced_motion():
    css = (HOME / "home.css").read_text(encoding="utf-8")
    assert "@media (prefers-reduced-motion:no-preference){html{scroll-behavior:smooth}}" in css
    assert css.count("scroll-behavior") == 1
