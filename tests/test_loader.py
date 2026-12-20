import json

import duckdb
import pytest

from triplog.loader import ResponseFormatError, read_details, read_search_response, replace_photos


def photo(photo_id, **fields):
    return {
        "id": photo_id,
        "user": {"name": "Sample", "links": {"html": "https://example.com/@sample"}},
        "links": {"html": f"https://example.com/{photo_id}"},
        "urls": dict.fromkeys(["raw", "full", "regular", "small", "thumb"], "https://example.com/i"),
        **fields,
    }


def stored(database):
    with duckdb.connect(str(database)) as connection:
        return connection.execute(
            "select photo_id, location_name, latitude from raw.unsplash_photos order by photo_id"
        ).fetchall()


def test_load_replaces_earlier_rows_and_accepts_missing_locations(tmp_path):
    database = tmp_path / "test.duckdb"
    replace_photos(database, [photo("old")], "first.json", {})
    photos = [
        photo("absent"),
        photo("null", location=None),
        photo("null_position", location={"name": "Example Temple", "position": None}),
        photo("positioned", location={"position": {"latitude": 35.0, "longitude": 135.0}}),
    ]

    for _ in range(2):
        assert replace_photos(database, photos, "second.json", {}) == 4
    assert stored(database) == [
        ("absent", None, None),
        ("null", None, None),
        ("null_position", "Example Temple", None),
        ("positioned", None, 35.0),
    ]


def test_failed_load_keeps_the_previous_rows(tmp_path):
    database = tmp_path / "test.duckdb"
    replace_photos(database, [photo("old")], "first.json", {})

    with pytest.raises(ResponseFormatError):
        replace_photos(database, [photo("new"), {"id": "broken"}], "second.json", {})
    assert stored(database) == [("old", None, None)]


def test_saved_detail_decides_the_location_and_the_search_keeps_the_description(tmp_path):
    database = tmp_path / "test.duckdb"
    searched = {"name": "From search", "position": {"latitude": 1.0, "longitude": 2.0}}
    photos = [
        photo("found", description="Fushimi Inari", alt_description="red gates"),
        photo("emptied", location=searched),
        photo("not_looked_up", location=searched),
    ]
    detailed = {
        "name": "From detail",
        "city": "Kyoto",
        "country": "Japan",
        "position": {"latitude": 35.0, "longitude": 135.0},
    }
    for photo_id, location in (("found", detailed), ("emptied", None)):
        body = {"id": photo_id, "description": "detail text", "location": location}
        (tmp_path / f"{photo_id}.json").write_text(json.dumps(body), encoding="utf-8")

    replace_photos(database, photos, "search.json", read_details(tmp_path, photos))

    with duckdb.connect(str(database)) as connection:
        rows = connection.execute(
            "select photo_id, description, alt_description, location_name, location_city, "
            "location_country, latitude, longitude, detail_file "
            "from raw.unsplash_photos order by photo_id"
        ).fetchall()
    folder = tmp_path.as_posix()
    assert rows == [
        ("emptied", None, None, None, None, None, None, None, f"{folder}/emptied.json"),
        ("found", "Fushimi Inari", "red gates", "From detail", "Kyoto", "Japan", 35.0, 135.0, f"{folder}/found.json"),
        ("not_looked_up", None, None, "From search", None, None, 1.0, 2.0, None),
    ]


def test_damaged_saved_detail_is_named_in_the_error(tmp_path):
    (tmp_path / "broken.json").write_text("{", encoding="utf-8")
    with pytest.raises(ResponseFormatError, match="broken.json"):
        read_details(tmp_path, [photo("broken")])


@pytest.mark.parametrize("content", ["not json", "[]", json.dumps({"errors": ["x"]})])
def test_unexpected_file_content_is_rejected(tmp_path, content):
    path = tmp_path / "response.json"
    path.write_text(content, encoding="utf-8")
    with pytest.raises(ResponseFormatError):
        read_search_response(path)
