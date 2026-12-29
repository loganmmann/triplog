"""data/cities.json against the migrations, so the file and the seeded cities cannot drift."""

from triplog.cities import CITIES
from triplog.db import connect

EXPECTED = [
    ("kyoto", "Kyoto", "京都市"), ("osaka", "Osaka", "大阪市"), ("tokyo", "Tokyo", "東京都"),
    ("nagoya", "Nagoya", "名古屋市"), ("hiroshima", "Hiroshima", "広島市"), ("nagasaki", "Nagasaki", "長崎市"),
    ("naha", "Naha", "那覇市"), ("yokohama", "Yokohama", "横浜市"), ("kobe", "Kobe", "神戸市"),
    ("kanazawa", "Kanazawa", "金沢市"), ("sendai", "Sendai", "仙台市"), ("sapporo", "Sapporo", "札幌市"),
    ("fukuoka", "Fukuoka", "福岡市"), ("nara", "Nara", "奈良市"),
]


def test_the_file_lists_the_fourteen_cities_in_pull_order():
    assert [(c["city_id"], c["name_en"], c["name_ja"]) for c in CITIES] == EXPECTED


def test_the_migrated_database_matches_the_file(migrated_db):
    with connect(migrated_db, read_only=True) as c:
        rows = c.execute(
            "select city_id, name_en, name_ja, pull_order, search_query = name_en from core.cities order by pull_order"
        ).fetchall()
    assert [r[:3] for r in rows] == EXPECTED
    assert [r[3] for r in rows] == list(range(1, 15))
    assert all(r[4] for r in rows)


def test_first_three_cities_wait_and_the_rest_are_paused(migrated_db):
    with connect(migrated_db, read_only=True) as c:
        states = dict(c.execute("select city_id, state from ops.city_pull_state").fetchall())
    assert states == {city_id: "waiting" if city_id in ("kyoto", "osaka", "tokyo") else "paused" for city_id, _, _ in EXPECTED}


def test_only_kyoto_osaka_and_tokyo_have_districts():
    counts = {c["city_id"]: len(c["districts"]) for c in CITIES if "districts" in c}
    assert counts == {"kyoto": 11, "osaka": 24, "tokyo": 23}
