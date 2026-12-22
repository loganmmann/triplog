import json
import re
from pathlib import Path

TRIPS = Path(__file__).resolve().parents[1] / "web-shaded" / "home" / "trips"
TEXT_FIELDS = {"photo", "title", "tagline", "description"}
SHAPE = re.compile(r"\d+/\d+")


def load_trips():
    return json.loads((TRIPS / "trips.json").read_text(encoding="utf-8"))


def assert_valid_trip(trip):
    assert set(trip) <= TEXT_FIELDS | {"shape"}, trip
    for field in TEXT_FIELDS:
        assert isinstance(trip.get(field), str) and trip[field].strip(), (trip, field)
    if "shape" in trip:
        assert SHAPE.fullmatch(trip["shape"]), trip


def test_trips_json_is_a_list_of_valid_trips_without_dates():
    trips = load_trips()
    assert isinstance(trips, list) and trips
    for trip in trips:
        assert "date" not in trip
        assert_valid_trip(trip)


def test_every_photo_named_in_trips_json_is_in_the_photos_folder():
    for trip in load_trips():
        photo = TRIPS / "photos" / trip["photo"]
        assert photo.is_file() and photo.stat().st_size > 0, trip["photo"]


def test_trip_titles_are_unique():
    titles = [trip["title"] for trip in load_trips()]
    assert len(titles) == len(set(titles))


def test_the_readme_sample_is_a_valid_trip_with_every_field():
    readme = (TRIPS / "README.md").read_text(encoding="utf-8")
    [sample] = re.findall(r"```json\n(.*?)```", readme, re.DOTALL)
    trip = json.loads(sample)
    assert set(trip) == TEXT_FIELDS | {"shape"}
    assert_valid_trip(trip)
