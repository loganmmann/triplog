"""Hourly pull behaviour with a fake Unsplash. No real request is ever made."""

import json
import shutil
from datetime import UTC, datetime, timedelta

import httpx
import pytest

from triplog import hourly
from triplog.backfill import backfill
from triplog.db import connect
from triplog.hourly import AlreadyRunning, pull, run_lock
from triplog.migrate import migrate


def search_result(pid):
    return {
        "id": pid,
        "user": {"name": "Fake", "links": {"html": f"https://example.com/@{pid}"}},
        "links": {"html": f"https://example.com/{pid}"},
        "urls": dict.fromkeys(["raw", "full", "regular", "small", "thumb"], "https://example.com/i"),
    }


def detail(pid, name=None, city=None, country=None, lat=None, lon=None):
    return {
        **search_result(pid),
        "location": {"name": name, "city": city, "country": country, "position": {"latitude": lat, "longitude": lon}},
    }


class FakeUnsplash:
    def __init__(self, pages, details, status_for=None, total_pages=3, search_status=200, remaining=None):
        self.pages = pages          # {(query, page): [ids]}
        self.details = details      # {id: detail dict or 404}
        self.calls = []
        self.status_for = status_for or {}
        self.total_pages = total_pages
        self.search_status = search_status
        self.remaining = remaining  # calls made so far -> X-Ratelimit-Remaining

    def __call__(self, request):
        assert "client-id" in request.headers.get("authorization", "").lower()
        if request.url.path == "/search/photos":
            query, page = request.url.params["query"], int(request.url.params["page"])
            assert query != "Japan"
            assert request.url.params["per_page"] == "30"
            self.calls.append(("search", query, page))
            ids = self.pages.get((query, page), [])
            if self.search_status != 200:
                return httpx.Response(self.search_status, json={}, headers=self.headers())
            body = {"total": 90, "total_pages": self.total_pages, "results": [search_result(i) for i in ids]}
            return httpx.Response(200, json=body, headers=self.headers())
        pid = request.url.path.rsplit("/", 1)[-1]
        self.calls.append(("detail", pid))
        if pid in self.status_for:
            return httpx.Response(self.status_for[pid], json={}, headers=self.headers())
        body = self.details.get(pid, 404)
        if body == 404:
            return httpx.Response(404, json={"errors": ["Couldn't find Photo"]}, headers=self.headers())
        return httpx.Response(200, json=body, headers=self.headers())

    def headers(self):
        return {} if self.remaining is None else {"X-Ratelimit-Remaining": str(self.remaining(len(self.calls)))}


def kyoto_detail(pid, n):
    # distinct exact points in Kyoto, more than 50 m apart
    return detail(pid, f"{pid} Temple, Kyoto, Japan", "Kyoto", "Japan", 34.95 + n * 0.003, 135.70 + (n % 7) * 0.004)


def run(db, fake, **kwargs):
    return pull(db, transport=httpx.MockTransport(fake), use_nominatim=False, access_key="fake-key", **kwargs)


def age_requests(db, hours=2):
    with connect(db) as c:
        c.execute("update ops.api_requests set requested_at = requested_at - ?::interval", [f"{hours} hours"])


def scalar(db, sql, params=None):
    with connect(db, read_only=True) as c:
        return c.execute(sql, params or []).fetchone()[0]


def test_city_order_pages_of_30_and_search_by_city_name(bounded_db):
    fake = FakeUnsplash({}, {})
    run(bounded_db, fake, max_requests=3)
    assert [c[1] for c in fake.calls if c[0] == "search"] == ["Kyoto", "Osaka", "Tokyo"]
    with connect(bounded_db) as c:
        assert c.execute(
            "select city_id, state from ops.city_pull_state where city_id in ('kyoto', 'osaka', 'tokyo') order by city_id"
        ).fetchall() == [("kyoto", "exhausted"), ("osaka", "exhausted"), ("tokyo", "exhausted")]
        assert c.execute(
            "select distinct state from ops.city_pull_state where city_id not in ('kyoto', 'osaka', 'tokyo')"
        ).fetchall() == [("paused",)]


def test_request_budget_is_50_per_rolling_hour_across_runs(bounded_db):
    fake = kyoto_feed()
    first = run(bounded_db, fake)
    assert first["requests"] == 50
    assert len(fake.calls) == 50
    second = run(bounded_db, fake)
    assert second["requests"] == 0 and second["status"] == "stopped_rate_limit"
    assert len(fake.calls) == 50
    assert scalar(bounded_db, "select count(*) from ops.api_requests where service='unsplash'") == 50
    age_requests(bounded_db)
    third = run(bounded_db, fake)
    assert third["requests"] == 50


def test_legacy_request_log_counts_toward_the_budget(bounded_db, tmp_path):
    data = tmp_path / "data"
    (data / "raw").mkdir(parents=True)
    now = datetime.now(UTC)
    (data / "request_log.json").write_text(json.dumps([(now - timedelta(minutes=5)).isoformat()] * 40))
    backfill(bounded_db, data)
    ids = [f"k{i:03d}" for i in range(60)]
    fake = FakeUnsplash({("Kyoto", 1): ids[:30], ("Kyoto", 2): ids[30:]}, {p: kyoto_detail(p, n) for n, p in enumerate(ids)})
    assert run(bounded_db, fake)["requests"] == 10


def test_max_requests_can_only_go_lower(bounded_db):
    fake = FakeUnsplash({("Kyoto", 1): ["a1"]}, {"a1": kyoto_detail("a1", 1)})
    assert run(bounded_db, fake, max_requests=1)["requests"] == 1
    for bad in (51, 100, -1):
        with pytest.raises(ValueError):
            run(bounded_db, fake, max_requests=bad)
    with pytest.raises(SystemExit):
        hourly.main(["--database", str(bounded_db), "--max-requests", "51"])


def test_404_is_recorded_and_never_retried(bounded_db):
    fake = FakeUnsplash({("Kyoto", 1): ["gone", "ok1"]}, {"ok1": kyoto_detail("ok1", 1)})
    run(bounded_db, fake, max_requests=5)
    assert scalar(bounded_db, "select detail_status from core.photos where photo_id='gone'") == "not_found"
    assert scalar(bounded_db, "select rejection_reason from core.photos where photo_id='gone'") == "photo_unavailable"
    age_requests(bounded_db)
    run(bounded_db, fake, max_requests=5)
    assert [c for c in fake.calls if c == ("detail", "gone")] == [("detail", "gone")]
    assert scalar(bounded_db, "select detail_attempts from core.photos where photo_id='gone'") == 1


def test_upsert_and_backfill_are_idempotent(bounded_db, tmp_path):
    data = tmp_path / "data"
    shutil.copytree("data/raw", data / "raw") if __import__("os").path.isdir("data/raw") else (data / "raw").mkdir(parents=True)
    ids = ["p1", "p2", "p3"]
    fake = FakeUnsplash({("Kyoto", 1): ids, ("Kyoto", 2): ids}, {p: kyoto_detail(p, n) for n, p in enumerate(ids)})
    run(bounded_db, fake, max_requests=10)
    before = {t: scalar(bounded_db, f"select count(*) from {t}") for t in
              ("core.photos", "core.photo_discoveries", "core.locations", "core.spots")}
    raw_before = scalar(bounded_db, "select count(*) from raw.api_responses")
    # the same photos appear again on page 2: no new photo rows, no new detail lookups
    assert before["core.photos"] == 3
    assert [c for c in fake.calls if c[0] == "detail"] == [("detail", p) for p in ids]
    assert scalar(bounded_db, "select count(*) from core.photo_discoveries") == 6
    from triplog.validate import validate_all
    from triplog.spots import assign_spots
    with connect(bounded_db) as c:
        validate_all(c)
        assign_spots(c)
    after = {t: scalar(bounded_db, f"select count(*) from {t}") for t in before}
    assert before == after
    assert scalar(bounded_db, "select count(*) from raw.api_responses") == raw_before


def test_japan_only_location_is_skipped(bounded_db):
    ids = ["jp1", "jp2", "none1", "ok1"]
    details = {
        "jp1": detail("jp1", "Japan", None, "Japan"),
        "jp2": detail("jp2", None, None, "Japon"),
        "none1": detail("none1"),
        "ok1": kyoto_detail("ok1", 1),
    }
    fake = FakeUnsplash({("Kyoto", 1): ids}, details)
    run(bounded_db, fake, max_requests=10)
    with connect(bounded_db) as c:
        rows = dict(c.execute("select photo_id, validation_status || ':' || coalesce(rejection_reason, '') from core.photos").fetchall())
    assert rows["jp1"] == "rejected:country_only"
    assert rows["jp2"] == "rejected:country_only"
    assert rows["none1"] == "rejected:no_location"
    assert rows["ok1"] == "usable:"


def test_city_is_decided_by_coordinates_and_approximate_pins(bounded_db):
    ids = ["os1", "far1", "c1", "c2", "t1", "cn1"]
    details = {
        "os1": detail("os1", "Osaka Castle, Osaka, Japan", "Osaka", "Japan", 34.6873, 135.5262),
        "far1": detail("far1", "Chureito Pagoda, Fujiyoshida, Japan", "Fujiyoshida", "Japan", 35.5012, 138.8014),
        "c1": detail("c1", "Kyoto, Japan", "Kyoto", "Japan", 35.011564, 135.768149),
        "c2": detail("c2", "Kyoto, Japan", "Kyoto", "Japan", 35.011564, 135.768149),
        "t1": detail("t1", "Tokyo, Japan", None, "Japan", 35.6895, 139.6917),
        "cn1": detail("cn1", "Kyoto, Japan", "Kyoto", "Japan"),
    }
    fake = FakeUnsplash({("Kyoto", 1): ids}, details)
    run(bounded_db, fake, max_requests=10)
    with connect(bounded_db) as c:
        rows = {r[0]: r[1:] for r in c.execute(
            """select p.photo_id, p.validation_status, p.rejection_reason, p.assigned_city_id, l.location_key, l.is_approximate
               from core.photos p left join core.locations l using (location_id)""").fetchall()}
    assert rows["os1"] == ("usable", None, "osaka", "pt:34.687300,135.526200", False)
    assert rows["far1"][:2] == ("rejected", "outside_target_cities")
    assert rows["c1"] == ("usable", None, "kyoto", "city-center:kyoto", True)
    assert rows["c2"] == ("usable", None, "kyoto", "city-center:kyoto", True)
    assert rows["t1"] == ("usable", None, "tokyo", "city-center:tokyo", True)
    assert rows["cn1"] == ("usable", None, "kyoto", "city-center:kyoto", True)


def test_sample_rows_stay_separate(migrated_db, sample_dir, tmp_path):
    # a database that holds the SAMPLE rows in the legacy table
    from triplog.loader import read_details, read_search_response, replace_photos

    source = sample_dir / "SAMPLE_unsplash_search_kyoto.json"
    photos = read_search_response(source)
    replace_photos(migrated_db, photos, source.as_posix(), read_details(sample_dir / "photos", photos))
    migrate(migrated_db)
    from conftest import add_test_boundaries
    with connect(migrated_db) as c:
        add_test_boundaries(c)
    report = backfill(migrated_db, tmp_path / "nodata")
    assert report["legacy_sample_rows"] == 11
    assert scalar(migrated_db, "select count(*) from core.photos where rejection_reason = 'sample_data'") == 11
    assert scalar(migrated_db, "select count(*) from core.photos where validation_status = 'usable'") == 0
    assert scalar(migrated_db, "select count(*) from core.map_photos") == 0
    assert scalar(migrated_db, "select sum(rendered_photos) from ops.city_progress") == 0
    assert scalar(migrated_db, "select count(*) from raw.unsplash_photos") == 11  # legacy table untouched

    # SAMPLE ids returned by a search are stored but rejected, and never looked up or rendered
    fake = FakeUnsplash({("Kyoto", 1): ["SAMPLE-9001", "ok1"]}, {"ok1": kyoto_detail("ok1", 1)})
    run(migrated_db, fake, max_requests=10)
    assert ("detail", "SAMPLE-9001") not in fake.calls
    assert scalar(migrated_db, "select rejection_reason from core.photos where photo_id='SAMPLE-9001'") == "sample_data"
    assert scalar(migrated_db, "select count(*) from core.map_photos where starts_with(photo_id, 'SAMPLE')") == 0
    assert scalar(migrated_db, "select count(*) from raw.unsplash_photos") == 11


def test_lock_prevents_overlapping_runs(bounded_db):
    fake = FakeUnsplash({}, {})
    with run_lock(bounded_db):
        with pytest.raises(AlreadyRunning):
            run(bounded_db, fake)
    assert fake.calls == []
    run(bounded_db, fake, max_requests=0)


def test_dry_run_makes_no_request_and_writes_nothing(bounded_db, capsys):
    before = scalar(bounded_db, "select count(*) from ops.pull_runs")
    hourly.main(["--database", str(bounded_db), "--dry-run"])
    plan = json.loads(capsys.readouterr().out)
    assert plan["dry_run"] is True and plan["requests_allowed_now"] == 50
    assert scalar(bounded_db, "select count(*) from ops.pull_runs") == before
    assert scalar(bounded_db, "select count(*) from ops.api_requests") == 0


def test_stops_when_all_three_cities_have_100_rendered(bounded_db):
    with connect(bounded_db) as c:
        n = 0
        for city, (lat, lon) in (("kyoto", (35.0, 135.7)), ("osaka", (34.6, 135.45)), ("tokyo", (35.7, 139.7))):
            for spot in range(10):
                key = f"{city}-{spot}"
                c.execute(
                    """insert into core.locations (location_key, spot_key, city_id, latitude, longitude, geom,
                           coordinate_source, coordinate_precision) values (?, ?, ?, ?, ?, ST_Point(?, ?), 'unsplash_photo', 'exact')""",
                    [key, key, city, lat + spot * 0.002, lon, lon, lat + spot * 0.002])
                lid = c.execute("select location_id from core.locations where location_key = ?", [key]).fetchone()[0]
                for j in range(10):
                    n += 1
                    c.execute(
                        """insert into core.photos (photo_id, location_id, assigned_city_id, city_assignment_method, validation_status)
                           values (?, ?, ?, 'coordinates_boundary', 'usable')""", [f"full{n}", lid, city])
        from triplog.spots import assign_spots
        assign_spots(c)
    fake = FakeUnsplash({}, {})
    summary = run(bounded_db, fake)
    assert summary["status"] == "nothing_to_do"
    assert fake.calls == []


def test_responses_are_append_only_and_key_is_never_logged(bounded_db, capsys, monkeypatch):
    monkeypatch.setenv("UNSPLASH_ACCESS_KEY", "secret-key-value")
    ids = ["p1"]
    fake = FakeUnsplash({("Kyoto", 1): ids}, {"p1": kyoto_detail("p1", 1)})
    pull(bounded_db, transport=httpx.MockTransport(fake), use_nominatim=False, max_requests=2)
    out = capsys.readouterr()
    assert "secret-key-value" not in out.out + out.err
    with connect(bounded_db) as c:
        dump = json.dumps(c.execute("select * from ops.api_requests").fetchall(), default=str)
        dump += json.dumps(c.execute("select * from raw.api_responses").fetchall(), default=str)
        dump += json.dumps(c.execute("select * from ops.pull_runs").fetchall(), default=str)
    assert "secret-key-value" not in dump
    assert scalar(bounded_db, "select count(*) from raw.api_responses where endpoint='photo_detail'") == 1


def test_migration_is_idempotent_and_additive(tmp_path):
    from triplog.loader import replace_photos

    db = tmp_path / "m.duckdb"
    replace_photos(db, [{
        "id": "legacy1", "user": {"name": "x", "links": {"html": "u"}}, "links": {"html": "u"},
        "urls": dict.fromkeys(["raw", "full", "regular", "small", "thumb"], "u"),
    }], "f.json", {})
    assert migrate(db) == ["0002_v3_1_schema", "0003_photo_tags", "0004_add_eleven_cities"]
    assert migrate(db) == []
    assert scalar(db, "select count(*) from raw.unsplash_photos") == 1
    assert scalar(db, "select count(*) from ops.schema_migrations") == 3


@pytest.fixture(autouse=True)
def sleeps(monkeypatch):
    calls = []
    monkeypatch.setattr(hourly.time, "sleep", calls.append)
    return calls


def give_boundary(db, city, lat, lon):
    from conftest import box

    with connect(db) as c:
        c.execute(
            """update core.cities set boundary = ST_Multi(ST_GeomFromGeoJSON(?)), boundary_source = 'nominatim_polygon',
                   center_latitude = ?, center_longitude = ? where city_id = ?""",
            [json.dumps(box(lat - 0.1, lat + 0.1, lon - 0.1, lon + 0.1)), lat, lon, city],
        )


def set_state(db, state, *cities):
    with connect(db) as c:
        c.execute("update ops.city_pull_state set state = ? where city_id in (select unnest(?))", [state, list(cities)])


def seed_page(db, city, page, kind):
    """One search page holding one photo. kind: usable, elsewhere (usable in another city), empty,
    pending (detail not fetched) or saved_pending (place name waiting for Nominatim)."""
    pid = f"{city}-p{page}"
    assigned = {"usable": city, "elsewhere": "osaka" if city != "osaka" else "tokyo"}.get(kind)
    usable = assigned is not None
    place = ("Shuri Castle, Naha, Japan", "Naha", "Japan", "place_name_only") if kind == "saved_pending" else (None,) * 4
    lat, lon = (None, None)
    if usable:
        lat, lon = (c + page * 0.002 for c in {"kyoto": (35.0, 135.7), "osaka": (34.6, 135.45), "tokyo": (35.7, 139.7),
                                               "naha": (26.2, 127.7)}[assigned])
    with connect(db) as c:
        location = None
        if usable:
            c.execute(
                """insert into core.locations (location_key, spot_key, city_id, latitude, longitude, geom,
                       coordinate_source, coordinate_precision)
                   values (?, ?, ?, ?, ?, ST_Point(?, ?), 'unsplash_photo', 'exact')""",
                [pid, pid, assigned, lat, lon, lon, lat])
            location = c.execute("select location_id from core.locations where location_key = ?", [pid]).fetchone()[0]
        c.execute(
            """insert into core.photos (photo_id, location_id, assigned_city_id, city_assignment_method, validation_status,
                   rejection_reason, detail_status, unsplash_location_name, unsplash_location_city,
                   unsplash_location_country, location_status, unsplash_latitude, unsplash_longitude)
               values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            [pid, location, assigned, "coordinates_boundary" if usable else None,
             "usable" if usable else "rejected" if kind == "empty" else "pending",
             "no_location" if kind == "empty" else None, "pending" if kind == "pending" else "saved",
             *place[:3], "coordinates_only" if usable else place[3], lat, lon],
        )
        c.execute("insert into core.photo_discoveries (photo_id, city_id, search_page, result_position) values (?, ?, ?, 1)",
                  [pid, city, page])


def seed_history(db, city, kinds):
    for page, kind in enumerate(kinds, start=1):
        seed_page(db, city, page, kind)
    with connect(db) as c:
        c.execute("update ops.city_pull_state set state = 'active', next_search_page = ? where city_id = ?",
                  [len(kinds) + 1, city])


def japan_only(pid):
    return detail(pid, "Japan", None, "Japan")


def kyoto_feed(**kwargs):
    ids = [f"k{i:03d}" for i in range(210)]
    pages = {("Kyoto", p): ids[(p - 1) * 30: p * 30] for p in range(1, 8)}
    return FakeUnsplash(pages, {pid: kyoto_detail(pid, n) for n, pid in enumerate(ids)}, total_pages=7, **kwargs)


def naha_rows(db):
    with connect(db, read_only=True) as c:
        photos = c.execute("select photo_id, validation_status, rejection_reason, assigned_city_id, detail_status from core.photos where photo_id like 'naha-%' order by photo_id").fetchall()
        state = c.execute(
            "select state, next_search_page, pages_fetched from ops.city_pull_state where city_id = 'naha'").fetchone()
    return photos, state


def test_naha_like_history_stops_naha_without_a_request_and_starts_yokohama(bounded_db):
    set_state(bounded_db, "exhausted", "kyoto", "osaka", "tokyo")
    give_boundary(bounded_db, "naha", 26.2, 127.7)
    give_boundary(bounded_db, "yokohama", 35.4, 139.6)
    set_state(bounded_db, "waiting", "yokohama")
    seed_history(bounded_db, "naha", ["usable"] * 3 + ["empty"] * 8 + ["pending"])
    photos, _ = naha_rows(bounded_db)
    fake = FakeUnsplash({}, {})
    first = run(bounded_db, fake)
    assert first["stalled_cities"] == ["naha"]
    assert fake.calls == [("search", "Yokohama", 1)]
    after_first = naha_rows(bounded_db)
    assert after_first[0] == photos and after_first[1][0] == "exhausted"
    second = run(bounded_db, fake)
    assert second["stalled_cities"] == [] and len(fake.calls) == 1
    assert naha_rows(bounded_db) == after_first


def test_three_empty_pages_stop_a_live_run_and_the_next_city_starts(bounded_db):
    pages = {("Kyoto", p): [f"e{p}"] for p in range(1, 10)}
    fake = FakeUnsplash(pages, {f"e{p}": japan_only(f"e{p}") for p in range(1, 10)}, total_pages=20)
    summary = run(bounded_db, fake)
    assert [c for c in fake.calls if c[:2] == ("search", "Kyoto")] == [("search", "Kyoto", p) for p in (1, 2, 3)]
    assert ("search", "Osaka", 1) in fake.calls
    assert summary["stalled_cities"] == ["kyoto"]


@pytest.mark.parametrize("history, stops", [
    (["empty"] * 3, True),
    (["usable", "empty", "empty", "empty"], True),
    (["empty", "empty", "usable", "empty", "empty"], False),
    (["usable", "empty", "elsewhere", "empty"], True),
    (["empty", "empty", "saved_pending"], False),
    (["empty", "empty", "saved_pending", "empty", "empty"], False),
    (["empty", "empty", "empty", "saved_pending"], True),
])
def test_page_history_decides_whether_a_city_stops(bounded_db, history, stops):
    seed_history(bounded_db, "kyoto", history)
    fake = FakeUnsplash({}, {})
    summary = run(bounded_db, fake, max_requests=1)
    assert summary["stalled_cities"] == (["kyoto"] if stops else [])
    assert fake.calls == [("search", "Osaka", 1) if stops else ("search", "Kyoto", len(history) + 1)]


def test_pages_with_pending_details_keep_the_city_going_until_the_lookups_say_unusable(bounded_db):
    seed_history(bounded_db, "kyoto", ["empty", "empty", "pending"])
    fake = FakeUnsplash({}, {"kyoto-p3": japan_only("kyoto-p3")})
    summary = run(bounded_db, fake, max_requests=5)
    assert fake.calls == [("detail", "kyoto-p3"), ("search", "Osaka", 1), ("search", "Tokyo", 1)]
    assert summary["stalled_cities"] == ["kyoto"]


@pytest.mark.parametrize("kind", ["paused", "target_met"])
def test_paused_and_target_met_cities_are_not_judged(bounded_db, kind):
    seed_history(bounded_db, "kyoto", ["usable", "empty", "empty", "empty"])
    set_state(bounded_db, "exhausted", "osaka", "tokyo")
    if kind == "paused":
        set_state(bounded_db, "paused", "kyoto")
    else:
        from triplog.spots import assign_spots

        with connect(bounded_db) as c:
            c.execute("update core.cities set target_usable_photos = 1 where city_id = 'kyoto'")
            assign_spots(c)
        assert scalar(bounded_db, "select target_met from ops.city_progress where city_id = 'kyoto'")
    fake = FakeUnsplash({}, {})
    summary = run(bounded_db, fake)
    assert summary["status"] == "nothing_to_do" and summary["stalled_cities"] == [] and fake.calls == []
    assert scalar(bounded_db, "select state from ops.city_pull_state where city_id = 'kyoto'") != "exhausted"


def test_a_skipped_pending_photo_is_looked_up_when_a_later_city_finds_it(bounded_db):
    seed_history(bounded_db, "kyoto", ["pending", "empty", "empty", "empty"])
    osaka = detail("kyoto-p1", "Osaka Castle, Osaka, Japan", "Osaka", "Japan", 34.6873, 135.5262)
    fake = FakeUnsplash({("Osaka", 1): ["kyoto-p1"]}, {"kyoto-p1": osaka})
    run(bounded_db, fake, max_requests=2)
    assert fake.calls == [("search", "Osaka", 1), ("detail", "kyoto-p1")]
    assert scalar(bounded_db, "select assigned_city_id from core.photos where photo_id = 'kyoto-p1'") == "osaka"


def test_a_city_that_runs_out_of_pages_still_gets_its_last_details(bounded_db):
    ids = [f"k{i}" for i in range(6)]
    details = {p: kyoto_detail(p, n) for n, p in enumerate(ids)}
    fake = FakeUnsplash({("Kyoto", 1): ids[:3], ("Kyoto", 2): ids[3:]}, details, total_pages=2)
    summary = run(bounded_db, fake)
    assert sorted(c[1] for c in fake.calls if c[0] == "detail") == ids
    assert scalar(bounded_db, "select state from ops.city_pull_state where city_id = 'kyoto'") == "exhausted"
    assert summary["stalled_cities"] == []


def test_the_stop_rule_applies_with_no_request_budget(bounded_db):
    seed_history(bounded_db, "kyoto", ["empty"] * 3)
    fake = FakeUnsplash({}, {})
    summary = run(bounded_db, fake, max_requests=0)
    assert fake.calls == [] and summary["stalled_cities"] == ["kyoto"]
    assert scalar(bounded_db, "select state from ops.city_pull_state where city_id = 'kyoto'") == "exhausted"


def test_dry_run_names_the_cities_that_will_stop_and_stays_read_only(bounded_db):
    seed_history(bounded_db, "kyoto", ["pending", "empty", "empty", "empty"])
    runs = scalar(bounded_db, "select count(*) from ops.pull_runs")
    plan = hourly.dry_run(bounded_db, 50)
    assert plan["cities_that_will_stop"] == ["kyoto"] and plan["pending_detail_lookups"] == 0
    assert scalar(bounded_db, "select state from ops.city_pull_state where city_id = 'kyoto'") == "active"
    assert scalar(bounded_db, "select count(*) from ops.pull_runs") == runs


@pytest.mark.parametrize("remaining, expected", [
    (lambda n: max(30 - n, 0), 30),
    (None, 50),
    (lambda n: 1000, 50),
])
def test_requests_follow_the_smaller_of_the_ledger_and_the_header(bounded_db, remaining, expected):
    summary = run(bounded_db, kyoto_feed(remaining=remaining))
    assert summary["requests"] == expected
    assert summary["status"] == "stopped_rate_limit"


@pytest.mark.parametrize("status", [403, 429])
@pytest.mark.parametrize("where", ["search", "detail"])
def test_403_and_429_stop_the_run_after_one_request(bounded_db, monkeypatch, capsys, status, where):
    if where == "search":
        fake = FakeUnsplash({}, {}, search_status=status)
    else:
        seed_history(bounded_db, "kyoto", ["pending"])
        fake = FakeUnsplash({}, {}, status_for={"kyoto-p1": status})
    real_pull = hourly.pull
    monkeypatch.setattr(hourly, "pull", lambda database, **kw: real_pull(
        database, transport=httpx.MockTransport(fake), access_key="fake-key", **kw))
    hourly.main(["--database", str(bounded_db), "--no-nominatim"])
    summary = json.loads(capsys.readouterr().out)
    assert summary["status"] == "stopped_rate_limit" and summary["requests"] == 1
    assert len(fake.calls) == 1


def seed_ledger(db, count, age_seconds):
    with connect(db) as c:
        c.execute(
            """insert into ops.api_requests (service, endpoint, requested_at)
               select 'unsplash', 'search_photos', now() - ?::interval from range(?)""",
            [f"{age_seconds} seconds", count],
        )


def test_the_run_waits_for_the_slot_the_previous_run_still_holds(bounded_db, monkeypatch, sleeps):
    seed_ledger(bounded_db, 50, 59 * 60 + 30)

    def sleep_and_age(seconds):
        sleeps.append(seconds)
        with connect(bounded_db) as c:
            c.execute("update ops.api_requests set requested_at = requested_at - ?::interval", [f"{seconds} seconds"])

    monkeypatch.setattr(hourly.time, "sleep", sleep_and_age)
    summary = run(bounded_db, kyoto_feed())
    assert summary["requests"] == 50
    assert len(sleeps) == 1 and 20 < sleeps[0] < 31
    assert summary["waited_seconds"] == round(sleeps[0])


@pytest.mark.parametrize("old_requests, age_seconds, remaining, expected", [
    (50, 30 * 60, None, 0),
    (49, 59 * 60 + 30, lambda n: 0, 1),
])
def test_no_wait_when_the_slot_is_too_far_away_or_the_header_says_zero(
        bounded_db, sleeps, old_requests, age_seconds, remaining, expected):
    seed_ledger(bounded_db, old_requests, age_seconds)
    summary = run(bounded_db, kyoto_feed(remaining=remaining))
    assert summary["requests"] == expected and summary["status"] == "stopped_rate_limit"
    assert sleeps == [] and summary["waited_seconds"] == 0
