import re
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit

import pytest

SHADED = Path(__file__).resolve().parents[1] / "web-shaded"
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
    assert url == f"/{fragment}"


def test_my_work_is_a_link_inside_the_heading():
    assert re.search(r'<h2 class="rank"><a href="/#my-trips">My Work</a></h2>', MAP_PAGE.read_text(encoding="utf-8"))
