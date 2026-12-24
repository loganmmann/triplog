"""The target cities, in pull order, from data/cities.json."""

import json
from pathlib import Path

CITIES_FILE = Path(__file__).resolve().parents[2] / "data" / "cities.json"

CITIES = json.loads(CITIES_FILE.read_text(encoding="utf-8"))
