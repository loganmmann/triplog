"""Photo tag rules: text preparation, time of day, subjects, and reruns."""

from test_hourly_pull import FakeUnsplash, kyoto_detail, run
from triplog import tags
from triplog.db import connect


def detail(tag_titles=(), description=None, alt=None):
    return {"tags": [{"type": "search", "title": t} for t in tag_titles],
            "description": description, "alt_description": alt}


def result(tag_titles=(), description=None, alt=None):
    return tags.classify(tags.sources_from_detail(detail(tag_titles, description, alt)))


def test_text_preparation_and_whole_words():
    assert tags.prepare("Kiyomizu-dera") == " kiyomizu dera "
    assert tags.prepare("night-time") == " night time "
    assert tags.prepare("Kyoto\u2019s") == " kyoto's "
    assert result(alt="a knight in armour")["time_of_day"] == "daylight"


def test_phrase_does_not_span_from_tags_into_description():
    assert result(["golden"], description="hour of the ox")["time_of_day"] == "daylight"
    assert result(["golden hour"])["time_of_day"] == "golden_hour"


def test_evening_is_golden_hour_and_night_wins():
    assert result(alt="kyoto street in the evening")["time_of_day"] == "golden_hour"
    both = result(["dusk"], alt="cityscape at night with glowing signs")
    assert both["time_of_day"] == "night"
    assert both["time_of_day_is_default"] is False


def test_daylight_is_the_default():
    r = result(alt="temple gate during daytime")
    assert r["time_of_day"] == "daylight" and r["time_of_day_is_default"] is True


def test_midnight_in_paris_is_not_night():
    assert result(description="it was one of those evenings you know from movies like midnight in paris, a rainy evening")["time_of_day"] == "golden_hour"


def test_castle_exception():
    castle = result(["osaka castle", "pagoda"], alt="white and green temple")
    assert castle["is_temples_shrines"] is False and castle["is_architecture"] is True
    own = result(["castle", "temple"], alt="temple")
    assert own["is_temples_shrines"] is True


def test_people_source_rules():
    assert result(["woman", "people"], alt="a group of kites flying in the air")["is_people"] is False
    assert result(alt="two women in kimono")["is_people"] is True
    assert result(["kimono"])["is_people"] is True
    assert result(alt="crowded street with signs")["is_people"] is True
    assert result(description="crowded")["is_people"] is False


def test_water_words_are_nature():
    assert result(alt="a boat on a canal")["is_nature_blossoms"] is True


def test_buildings_are_not_architecture():
    assert result(["building", "buildings", "cityscape"])["is_architecture"] is False


def test_rules_hash_is_pinned():
    assert tags.RULES_VERSION == "tags_v1"
    assert tags.rules_sha256() == "e6deab12b2ee3ad3475216105c748549607bdbdc23b43e8198ed27978ad0b1d8"


PHOTO_TEXT = {
    "p1": {"tags": [{"title": "temple"}], "description": None, "alt_description": "a gate at night"},
    "p2": {"tags": [], "description": "A street at sunset", "alt_description": None},
    "p3": {"tags": [{"title": "garden"}], "description": None, "alt_description": "green trees"},
}


def pull_photos(db, offset=0):
    ids = list(PHOTO_TEXT)
    fake = FakeUnsplash(
        {("Kyoto", 1): ids}, {p: kyoto_detail(p, n + offset) | PHOTO_TEXT[p] for n, p in enumerate(ids)}
    )
    run(db, fake, max_requests=5)


def tag_rows(db):
    with connect(db, read_only=True) as c:
        return c.execute("select * from core.photo_tags order by photo_id").fetchall()


def test_tag_pass_writes_tags_and_a_second_run_writes_nothing(bounded_db):
    pull_photos(bounded_db)
    assert tags.run(bounded_db)["photos_written"] == 3
    with connect(bounded_db, read_only=True) as c:
        assert c.execute(
            "select photo_id, time_of_day, is_temples_shrines, is_streets, is_nature_blossoms from core.photo_tags order by 1"
        ).fetchall() == [
            ("p1", "night", True, False, False),
            ("p2", "golden_hour", False, True, False),
            ("p3", "daylight", False, False, True),
        ]
    before = tag_rows(bounded_db)
    second = tags.run(bounded_db)
    assert second["photos_written"] == 0 and second["photos_unchanged"] == 3
    assert tag_rows(bounded_db) == before


def test_dry_run_writes_nothing(bounded_db):
    pull_photos(bounded_db)
    assert tags.run(bounded_db, dry_run=True)["photos_to_write"] == 3
    with connect(bounded_db, read_only=True) as c:
        for table in ("core.photo_tags", "core.photo_tag_matches", "ops.tag_rules"):
            assert c.execute(f"select count(*) from {table}").fetchone()[0] == 0
