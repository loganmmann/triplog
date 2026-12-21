import importlib.util
import json
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "web-shaded" / "export_shaded_data.py"
spec = importlib.util.spec_from_file_location("export_shaded_data", SCRIPT)
export_shaded_data = importlib.util.module_from_spec(spec)
spec.loader.exec_module(export_shaded_data)

CITY = {
    "city_id": "tokyo", "name_en": "Tokyo", "name_ja": "東京都",
    "center_latitude": 35.68, "center_longitude": 139.76,
}


def square(lng, lat, size=0.2):
    return [[[lng, lat], [lng + size, lat], [lng + size, lat + size], [lng, lat + size], [lng, lat]]]


def photo(photo_id, approximate, rank, **overrides):
    row = {
        "photo_id": photo_id, "city_id": "tokyo", "city_rank": rank,
        "spot_anchor_latitude": 35.7, "spot_anchor_longitude": 139.8, "latitude": 35.71, "longitude": 139.81,
        "is_approximate": approximate, "location_name": "Somewhere", "district_name": "Ward",
        "description": None, "alt_description": "a street at night",
        "photographer_name": "Ann", "photographer_url": "https://unsplash.com/@ann",
        "photo_url": "https://unsplash.com/photos/a-1", "image_url_small": "https://images.unsplash.com/a?w=400",
        "image_url_thumb": "https://images.unsplash.com/a?w=200", "color": "#000000", "width": 400, "height": 300,
    }
    return row | overrides


def city_row(polygons):
    boundary = {"type": "MultiPolygon", "coordinates": polygons}
    return CITY | {"boundary_geojson": json.dumps(boundary)}


def test_islands_far_from_the_centre_are_left_out_of_the_drawing():
    mainland, island = square(139.6, 35.5), square(139.5, 33.5)
    data = export_shaded_data.build([city_row([mainland, island])], [])
    assert len(data["cities"][0]["boundary"]) == 1
    assert data["cities"][0]["boundary"][0][0][0] == [139.6, 35.5]


def test_exact_photos_use_the_spot_anchor_and_approximate_photos_use_the_city_centre():
    photos = [photo("exact", False, 1), photo("rough", True, 2)]
    data = export_shaded_data.build([city_row([square(139.6, 35.5)])], photos)
    by_id = {p["id"]: p for p in data["cities"][0]["photos"]}
    assert (by_id["exact"]["lng"], by_id["exact"]["lat"]) == (139.8, 35.7)
    assert (by_id["rough"]["lng"], by_id["rough"]["lat"]) == (139.76, 35.68)
    assert by_id["rough"]["approximate"] is True


def test_photos_are_ordered_by_city_rank_and_carry_no_tag_fields():
    photos = [photo("b", False, 2), photo("a", False, 1), photo("other", False, 1, city_id="kyoto")]
    data = export_shaded_data.build([city_row([square(139.6, 35.5)])], photos)
    records = data["cities"][0]["photos"]
    assert [p["id"] for p in records] == ["a", "b"]
    assert not {"time", "subjects", "tags"} & set(records[0])


def test_unsplash_links_carry_the_referral_parameters():
    data = export_shaded_data.build([city_row([square(139.6, 35.5)])], [photo("a", False, 1)])
    record = data["cities"][0]["photos"][0]
    assert "utm_source=triplog" in record["photographerUrl"]
    assert "utm_source=triplog" in record["photoUrl"]
