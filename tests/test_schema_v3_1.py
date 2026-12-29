"""The 43 scratch checks of schema v3.1, ported to the repo's migrated schema.

Spot clustering uses the production code (triplog.spots.assign_spots).
"""

from pathlib import Path

import duckdb
import pytest

from triplog.db import connect
from triplog.migrate import migrate
from triplog.spots import assign_spots

RESULTS: list[tuple[str, bool]] = []
STATE: dict = {}


def check(name, cond, detail=""):
    RESULTS.append((name, bool(cond)))
    assert cond, f"{name} {detail}"


def loc(c, key, lat, lon, city, approx=False, src=None, prec=None):
    src = src or ("city_center_default" if key.startswith("city-center") else "unsplash_photo")
    prec = prec or (
        "shared_point" if approx and src == "unsplash_photo" else "city_center_default" if approx else "exact"
    )
    spot_key = key if key.startswith("city-center") else f"{lat:.6f},{lon:.6f}"
    c.execute(
        """insert into core.locations (location_key, spot_key, latitude, longitude, geom, city_id,
                 coordinate_source, coordinate_precision, is_approximate)
                 values (?, ?, ?, ?, ST_Point(?, ?), ?, ?, ?, ?)""",
        [key, spot_key, lat, lon, lon, lat, city, src, prec, approx],
    )
    return c.execute("select location_id from core.locations where location_key = ?", [key]).fetchone()[0]


def photo(c, pid, location_id, city, seen, method="coordinates_boundary"):
    c.execute(
        """insert into core.photos (photo_id, location_id, assigned_city_id, city_assignment_method,
                 validation_status, first_seen_at) values (?, ?, ?, ?, 'usable', ?)""",
        [pid, location_id, city, method, seen],
    )


LAT0, LON0 = 35.0000, 135.7700
M_LAT = 1 / 111194.92664455874


def north(m):
    return LAT0 + m * M_LAT


@pytest.fixture(scope="module")
def c(tmp_path_factory):
    database = tmp_path_factory.mktemp("schema") / "v3_1.duckdb"
    migrate(database)
    assert migrate(database) == [], "second migration run must apply nothing"
    connection = connect(database)
    yield connection
    connection.close()


def test_00_seeds(c):
    seeds = c.execute(
        "select city_id, target_usable_photos, max_photos_per_spot, spot_radius_m from core.cities order by pull_order"
    ).fetchall()
    first_three = [("kyoto", 100, 10, 50.0), ("osaka", 100, 10, 50.0), ("tokyo", 100, 10, 50.0)]
    added = [(city, 100, 10, 50.0) for city in (
        "nagoya", "hiroshima", "nagasaki", "naha", "yokohama", "kobe",
        "kanazawa", "sendai", "sapporo", "fukuoka", "nara")]
    assert seeds == first_three + added


def test_01_radius_grouping_and_chain(c):
    loc(c, "A", north(0), LON0, "kyoto")
    loc(c, "B", north(20), LON0, "kyoto")
    loc(c, "C", north(200), LON0, "kyoto")
    loc(c, "P", north(1000), LON0, "kyoto")
    loc(c, "Q", north(1040), LON0, "kyoto")
    loc(c, "R", north(1080), LON0, "kyoto")
    assign_spots(c, 1)
    spots = dict(c.execute(
        "select location_key, spot_id from core.locations where location_key in ('A','B','C','P','Q','R')"
    ).fetchall())
    STATE["spots"] = spots
    check("B 20 m from A is in the same spot", spots["A"] == spots["B"])
    check("C 200 m from A is in a different spot", spots["A"] != spots["C"])
    check("chain: Q joins P (40 m)", spots["Q"] == spots["P"])
    check("chain: R does not join P (80 m from anchor), starts its own spot", spots["R"] != spots["P"])


def test_02_stability_across_runs(c):
    before = dict(c.execute("select location_id, spot_id from core.locations where spot_id is not null").fetchall())
    spots_before = c.execute("select count(*) from core.spots").fetchone()[0]
    loc(c, "N_later", north(-30), LON0, "kyoto")
    loc(c, "R2_later", north(1090), LON0, "kyoto")
    assign_spots(c, 2)
    assign_spots(c, 3)
    after = dict(c.execute(
        "select location_id, spot_id from core.locations where location_id in (select unnest(?::bigint[]))",
        [list(before.keys())],
    ).fetchall())
    check("earlier spot assignments unchanged after new locations arrive", before == after)
    new = dict(c.execute(
        "select location_key, spot_id from core.locations where location_key in ('N_later','R2_later')"
    ).fetchall())
    check("new location 30 m from A joins A's spot", new["N_later"] == STATE["spots"]["A"])
    check("new location near R joins R's spot", new["R2_later"] == STATE["spots"]["R"])
    check("no existing spot was removed", c.execute("select count(*) from core.spots").fetchone()[0] >= spots_before)


def progress(c, city):
    return c.execute(
        """select rendered_photos, rendered_approximate_photos, rendered_exact_photos, hidden_over_spot_cap,
                  hidden_over_city_limit, target_met, counted_photos_needed, usable_photos_stored
           from ops.city_progress where city_id = ?""",
        [city],
    ).fetchone()


def test_03_approximate_count_toward_target_not_cap(c):
    A, B = c.execute("select location_id from core.locations where location_key in ('A','B') order by location_key").fetchall()
    A, B = A[0], B[0]
    for i in range(12):
        photo(c, f"ab{i:02d}", A if i % 2 == 0 else B, "kyoto", f"2026-12-20 01:{i:02d}:00+00")
    S = loc(c, "shared-kyoto", 35.011564, 135.768149, "kyoto", approx=True)
    for i in range(15):
        photo(c, f"sh{i:02d}", S, "kyoto", f"2026-12-20 02:{i:02d}:00+00")
    CC = loc(c, "city-center:kyoto", 35.0116, 135.7681, "kyoto", approx=True)
    for i in range(3):
        photo(c, f"co{i}", CC, "kyoto", f"2026-12-20 03:0{i}:00+00", method="city_name_only")
    check("approximate locations have no spot",
          c.execute("select count(*) from core.locations where is_approximate and spot_id is not null").fetchone()[0] == 0)
    try:
        c.execute("update core.locations set spot_id = 1, spot_assigned_at = now() where location_id = ?", [S])
        refused = False
    except duckdb.Error as error:
        refused = "CHECK" in str(error)
    check("CHECK refuses a spot on an approximate location", refused)
    prog = progress(c, "kyoto")
    check("15 + 3 approximate photos are rendered and count, although more than 10 share the centre", prog[1] == 18)
    check("spot A/B renders 10 of its 12 exact photos", prog[2] == 10 and prog[3] == 2)
    check("approximate photos ranked alongside exact ones count toward the 100", prog[0] == 28)


def test_04_city_limit(c):
    for k in range(20):
        lid = loc(c, f"osaka-spot-{k}", 34.60 + k * 0.005, 135.50, "osaka")
        for j in range(5):
            photo(c, f"os{k:02d}{j}", lid, "osaka", f"2026-12-20 04:{k:02d}:{j:02d}+00")
    SO = loc(c, "city-center:osaka", 34.6937, 135.5023, "osaka", approx=True)
    for j in range(10):
        photo(c, f"osa{j}", SO, "osaka", f"2026-12-20 05:00:{j:02d}+00", method="city_name_only")
    assign_spots(c, 4)
    prog = progress(c, "osaka")
    check("Osaka has 110 usable photos stored", prog[7] == 110)
    check("Osaka renders exactly 100", prog[0] == 100 and prog[5] is True)
    check("Osaka hides 10 as over_city_limit", prog[4] == 10)
    check("map_photos for Osaka has 100 rows",
          c.execute("select count(*) from core.map_photos where city_id='osaka'").fetchone()[0] == 100)
    check("hidden_photos for Osaka has 10 rows, all over_city_limit",
          c.execute("select count(*), count(*) filter (where hidden_reason='over_city_limit') from core.hidden_photos where city_id='osaka'").fetchone() == (10, 10))


def test_05_limits_everywhere(c):
    mx = c.execute("select max(n) from (select spot_id, count(*) n from core.map_photos where spot_id is not null group by spot_id)").fetchone()[0]
    check("no spot has more than 10 rendered photos", mx <= 10, mx)
    mc = c.execute("select max(n) from (select city_id, count(*) n from core.map_photos group by city_id)").fetchone()[0]
    check("no city has more than 100 rendered photos", mc <= 100, mc)
    check("map_photos and hidden_photos do not overlap",
          c.execute("select count(*) from core.map_photos m join core.hidden_photos h using (photo_id)").fetchone()[0] == 0)
    check("every usable photo is either rendered or hidden",
          c.execute("select count(*) from core.photos where validation_status='usable'").fetchone()[0]
          == c.execute("select count(*) from core.map_photos").fetchone()[0]
          + c.execute("select count(*) from core.hidden_photos").fetchone()[0])
    check("approximate rendered photos carry the approximate note",
          c.execute("select count(*) from core.map_photos where is_approximate and approximate_note is null").fetchone()[0] == 0)


def status(c, ids):
    marks = ", ".join("?" for _ in ids)
    return dict(c.execute(f"select photo_id, render_status from core.photo_render_status where photo_id in ({marks})", ids).fetchall())


def test_06_grading(c):
    c.execute("insert into core.photo_grades (photo_id, scoring_method, quality_score) values ('ab11', 'test', 0.99)")
    r0 = status(c, ["ab11", "ab10"])
    check("with no current method set, the grade of ab11 is ignored", r0["ab11"] != "rendered", str(r0))
    c.execute("update ops.render_settings set current_scoring_method = 'test' where settings_id = 1")
    r = status(c, ["ab11", "ab10", "ab09"])
    check("graded photo ab11 becomes rendered", r["ab11"] == "rendered")
    check("spot A/B still renders at most 10", c.execute(
        "select count(*) from core.map_photos m join core.locations l using (location_id) where l.spot_id = ?",
        [STATE["spots"]["A"]]).fetchone()[0] == 10)


def test_08_old_scoring_method_cannot_win(c):
    c.execute("insert into core.photo_grades (photo_id, scoring_method, scoring_version, quality_score, graded_at) values ('ab09', 'old_method', '0', 5.0, now() + interval 1 hour)")
    r = status(c, ["ab11", "ab10", "ab09"])
    check("old method score on ab09 does not make ab09 rendered", r["ab09"] != "rendered")
    check("current method still renders ab11", r["ab11"] == "rendered")
    check("render view score for ab09 ignores the old method",
          c.execute("select quality_score from core.photo_render_status where photo_id='ab09'").fetchone()[0] is None)
    c.execute("insert into core.photo_grades (photo_id, scoring_method, scoring_version, quality_score) values ('ab09', 'test', 'v2', 9.0)")
    check("without a version set, any version of the current method counts",
          c.execute("select quality_score from core.photo_render_status where photo_id='ab09'").fetchone()[0] == 9.0)
    c.execute("update ops.render_settings set current_scoring_version = 'v1' where settings_id = 1")
    check("with version v1 set, the v2 grade of ab09 is ignored",
          c.execute("select quality_score from core.photo_render_status where photo_id='ab09'").fetchone()[0] is None)
    c.execute("update ops.render_settings set current_scoring_version = null where settings_id = 1")
    try:
        c.execute("insert into ops.render_settings (settings_id) values (2)")
        refused = False
    except duckdb.Error as error:
        refused = "CHECK" in str(error) or "constraint" in str(error).lower()
    check("second render_settings row refused", refused)
    check("render_settings still has one row after rerunning schema",
          c.execute("select count(*) from ops.render_settings").fetchone()[0] == 1)
    schema = Path(__file__).resolve().parents[1] / "migrations" / "0002_v3_1_schema.sql"
    check("usable comment says eligible to render", "eligible to render" in schema.read_text(encoding="utf-8"))


def test_07_upserts(c):
    cnt_before = c.execute("select count(*) from core.photos").fetchone()[0]
    for s in [
        "insert into core.photos (photo_id) values ('ab00') on conflict (photo_id) do update set last_seen_at = now()",
        "insert into core.photos (photo_id, description) values ('ab01', 'changed') on conflict (photo_id) do update set description = excluded.description",
        "update core.locations set name = 'Fushimi Inari' where location_key = 'A'",
        "update core.cities set spot_radius_m = 60 where city_id = 'kyoto'",
        "insert into core.photo_discoveries (photo_id, city_id, search_page) values ('ab00', 'kyoto', 1) on conflict do nothing",
        "insert into core.photo_discoveries (photo_id, city_id, search_page) values ('ab00', 'kyoto', 1) on conflict do nothing",
    ]:
        try:
            c.execute(s)
            ok = True
        except duckdb.Error:
            ok = False
        check("upsert/update ok: " + s[:70], ok)
    check("re-upsert did not duplicate photos", c.execute("select count(*) from core.photos").fetchone()[0] == cnt_before)
    check("re-upsert did not duplicate discoveries", c.execute("select count(*) from core.photo_discoveries").fetchone()[0] == 1)
    c.execute("update core.cities set spot_radius_m = 50 where city_id = 'kyoto'")


def test_09_radius_zero_refused(c):
    try:
        c.execute("update core.cities set spot_radius_m = 0 where city_id = 'tokyo'")
        refused = False
    except duckdb.Error as error:
        refused = "CHECK" in str(error)
    check("radius 0 refused", refused)


def test_99_count_of_ported_checks():
    assert len(RESULTS) == 43, f"{len(RESULTS)} ported checks ran, expected 43"
    assert all(ok for _, ok in RESULTS)
