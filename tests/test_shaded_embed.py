import json
import shutil
import subprocess
from html.parser import HTMLParser
from pathlib import Path

import pytest

INDEX = Path(__file__).resolve().parents[1] / "web-shaded" / "index.html"


class InlineScripts(HTMLParser):
    def __init__(self):
        super().__init__()
        self.code = []
        self.inline = False

    def handle_starttag(self, tag, attrs):
        self.inline = tag == "script" and "src" not in dict(attrs)

    def handle_endtag(self, tag):
        self.inline = False

    def handle_data(self, data):
        if self.inline:
            self.code.append(data)


def classes_on_html(query):
    if shutil.which("node") is None:
        pytest.skip("node is not on PATH")
    parser = InlineScripts()
    parser.feed(INDEX.read_text(encoding="utf-8"))
    script = f"""
const classes = new Set();
globalThis.location = {{search: {json.dumps(query)}}};
globalThis.document = {{documentElement: {{classList: {{add: name => classes.add(name)}}}}}};
{"".join(parser.code)}
console.log(JSON.stringify([...classes]));
"""
    result = subprocess.run(["node", "--input-type=module"], input=script, capture_output=True, text=True, check=True)
    return json.loads(result.stdout)


def test_the_embed_query_turns_on_embed_mode():
    assert classes_on_html("?embed") == ["embed"]


def test_the_map_stays_in_normal_mode_without_the_query():
    assert classes_on_html("") == []
    assert classes_on_html("?city=kyoto") == []
