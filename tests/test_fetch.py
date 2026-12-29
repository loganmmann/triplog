import json
import re
from datetime import UTC, datetime, timedelta

import httpx
import pytest

from triplog import cli

FAKE_KEY = "fake-key-for-tests"
BODY = b'{"total": 0, "total_pages": 0, "results": []}'
IDS = [f"photo_-{number:04}" for number in range(20)]


def search_body(photo_ids):
    return json.dumps({"results": [{"id": photo_id} for photo_id in photo_ids]}).encode()


def detail_body(photo_id):
    return json.dumps({"id": photo_id, "location": {"city": "Kyoto"}}).encode()


def detail_response(photo_id, remaining="49"):
    return httpx.Response(
        200, content=detail_body(photo_id), headers={"X-Ratelimit-Remaining": remaining}
    )


class FakeUnsplash:
    """Answers requests in memory and keeps the request log as it was when each one arrived."""

    def __init__(self):
        self.requests = []
        self.log_at_request = None
        self.response = httpx.Response(200, content=BODY)
        self.details = {}
        self.error = None
        self.transport = httpx.MockTransport(self.answer)

    def answer(self, request):
        self.requests.append(request)
        self.log_at_request = logged_times()
        if self.error:
            raise self.error
        if request.url.path == "/search/photos":
            return self.response
        photo_id = request.url.path.removeprefix("/photos/")
        return self.details.get(photo_id) or detail_response(photo_id)

    def paths(self):
        return [request.url.path for request in self.requests]


@pytest.fixture(autouse=True)
def project(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("UNSPLASH_ACCESS_KEY", FAKE_KEY)


@pytest.fixture
def unsplash():
    return FakeUnsplash()


def logged_times():
    return json.loads(cli.REQUEST_LOG.read_text(encoding="utf-8"))


def write_log(*ages):
    now = datetime.now(UTC)
    write_log_text(json.dumps([(now - age).isoformat() for age in ages]))


def write_log_text(text):
    cli.REQUEST_LOG.parent.mkdir(exist_ok=True)
    cli.REQUEST_LOG.write_text(text, encoding="utf-8")


def save_raw(body):
    cli.RAW_FILE.parent.mkdir(parents=True)
    cli.RAW_FILE.write_bytes(body)


def save_detail(photo_id, body):
    cli.DETAILS_DIR.mkdir(parents=True, exist_ok=True)
    (cli.DETAILS_DIR / f"{photo_id}.json").write_bytes(body)


def saved_details():
    return {path.stem: path.read_bytes() for path in sorted(cli.DETAILS_DIR.glob("*"))}


def fetch_fails(unsplash, fresh=True):
    with pytest.raises(SystemExit) as exit_info:
        cli.fetch(fresh, unsplash.transport)
    assert isinstance(exit_info.value.code, str), "a message exits with code 1"
    return exit_info.value.code


def wait_seconds(message):
    return int(re.search(r"Try again in (\d+) seconds", message)[1])


def spaced(count, newest, gap):
    return [timedelta(seconds=newest + gap * position) for position in range(count)]


def test_first_fetch_sends_one_authenticated_request_and_saves_the_body(unsplash):
    cli.fetch(False, unsplash.transport)

    (request,) = unsplash.requests
    assert request.method == "GET"
    assert request.url.copy_with(query=None) == "https://api.unsplash.com/search/photos"
    assert dict(request.url.params) == {"query": "Kyoto", "per_page": "20"}
    assert request.headers["Authorization"] == f"Client-ID {FAKE_KEY}"
    assert request.headers["Accept-Version"] == "v1"
    assert cli.RAW_FILE.read_bytes() == BODY


def test_fetch_reuses_the_saved_response(unsplash, monkeypatch, capsys):
    monkeypatch.delenv("UNSPLASH_ACCESS_KEY")
    save_raw(search_body([]))

    cli.fetch(False, unsplash.transport)

    assert unsplash.requests == []
    assert cli.RAW_FILE.read_bytes() == search_body([])
    assert not cli.REQUEST_LOG.exists()
    assert "No request was made" in capsys.readouterr().out


def test_fresh_replaces_the_saved_response_with_one_request(unsplash):
    save_raw(b"saved")

    cli.fetch(True, unsplash.transport)

    assert len(unsplash.requests) == 1
    assert cli.RAW_FILE.read_bytes() == BODY


@pytest.mark.parametrize("key", [None, "", "  ", "fake\nkey", "fake\u2019key"])
def test_missing_or_malformed_key_makes_no_request(unsplash, monkeypatch, key):
    if key is None:
        monkeypatch.delenv("UNSPLASH_ACCESS_KEY")
    else:
        monkeypatch.setenv("UNSPLASH_ACCESS_KEY", key)

    fetch_fails(unsplash)

    assert unsplash.requests == []
    assert not cli.REQUEST_LOG.exists()


@pytest.mark.parametrize(
    ("ages", "expected_wait"),
    [
        (spaced(50, newest=100, gap=70), 70),
        (spaced(50, newest=1, gap=0), 3599),
        (spaced(60, newest=100, gap=50), 1050),
        (spaced(50, newest=-30, gap=0), 3630),
    ],
    ids=["50 this hour", "burst of 50", "60 this hour", "clock moved back"],
)
def test_fetch_refuses_at_the_hourly_limit_and_says_how_long_to_wait(unsplash, ages, expected_wait):
    write_log(*ages)
    before = logged_times()

    message = fetch_fails(unsplash)

    assert "No request was made" in message
    assert expected_wait - 2 <= wait_seconds(message) <= expected_wait
    assert unsplash.requests == []
    assert logged_times() == before


@pytest.mark.parametrize(
    "ages",
    [
        spaced(49, newest=0, gap=0),
        spaced(60, newest=3601, gap=10),
        spaced(49, newest=0, gap=0) + spaced(20, newest=3601, gap=10),
    ],
    ids=["49 just now", "60 before this hour", "49 this hour and 20 before"],
)
def test_fetch_proceeds_below_the_hourly_limit(unsplash, ages):
    write_log(*ages)
    cli.fetch(True, unsplash.transport)
    assert len(unsplash.requests) == 1


@pytest.mark.parametrize("text", ["", "not json", "{", "5", '{"a": 1}', "[1]", '["yesterday"]'])
def test_damaged_log_makes_no_request(unsplash, text):
    write_log_text(text)

    assert "request_log.json" in fetch_fails(unsplash)

    assert unsplash.requests == []
    assert cli.REQUEST_LOG.read_text(encoding="utf-8") == text


def test_request_is_logged_before_it_is_sent_without_the_key(unsplash):
    cli.fetch(True, unsplash.transport)

    assert len(unsplash.log_at_request) == 1
    (time,) = logged_times()
    assert datetime.now(UTC) - datetime.fromisoformat(time) < timedelta(minutes=1)


@pytest.mark.parametrize("status", [302, 401, 403, 429, 500])
def test_error_status_stops_after_one_logged_request(unsplash, status):
    save_raw(b"saved")
    unsplash.response = httpx.Response(
        status, headers={"Location": "https://example.com/", "X-Secret": "header-value"}
    )

    message = fetch_fails(unsplash)

    assert str(status) in message
    assert ("rate limit" in message) == (status in (403, 429))
    assert FAKE_KEY not in message and "header-value" not in message
    assert len(unsplash.requests) == 1
    assert len(logged_times()) == 1
    assert cli.RAW_FILE.read_bytes() == b"saved"


def test_network_failure_is_logged_and_not_retried(unsplash):
    unsplash.error = httpx.ConnectError(f"failed with {FAKE_KEY}")

    assert FAKE_KEY not in fetch_fails(unsplash)

    assert len(unsplash.requests) == 1
    assert len(logged_times()) == 1


def test_first_fetch_requests_the_search_and_every_detail_back_to_back(unsplash):
    unsplash.response = httpx.Response(200, content=search_body(IDS))
    started = datetime.now(UTC)

    cli.fetch(False, unsplash.transport)

    assert datetime.now(UTC) - started < timedelta(seconds=10)
    assert unsplash.paths() == ["/search/photos", *(f"/photos/{photo_id}" for photo_id in IDS)]
    for request in unsplash.requests:
        assert request.url.host == "api.unsplash.com"
        assert request.headers["Authorization"] == f"Client-ID {FAKE_KEY}"
        assert request.headers["Accept-Version"] == "v1"
    assert len(logged_times()) == 21
    assert saved_details() == {photo_id: detail_body(photo_id) for photo_id in IDS}


def test_saved_search_gets_only_the_missing_details(unsplash):
    save_raw(search_body(IDS))
    save_detail(IDS[0], b"already saved")

    cli.fetch(False, unsplash.transport)

    assert unsplash.paths() == [f"/photos/{photo_id}" for photo_id in IDS[1:]]
    assert saved_details()[IDS[0]] == b"already saved"


def test_complete_details_need_no_request_and_no_key(unsplash, monkeypatch, capsys):
    save_raw(search_body(IDS))
    cli.fetch(False, unsplash.transport)
    unsplash.requests.clear()
    monkeypatch.delenv("UNSPLASH_ACCESS_KEY")

    cli.fetch(False, unsplash.transport)

    assert unsplash.requests == []
    assert len(logged_times()) == 20
    assert "No request was made" in capsys.readouterr().out


def test_missing_key_refuses_detail_lookups(unsplash, monkeypatch):
    save_raw(search_body(IDS))
    monkeypatch.delenv("UNSPLASH_ACCESS_KEY")

    assert "UNSPLASH_ACCESS_KEY is not set" in fetch_fails(unsplash, fresh=False)

    assert unsplash.requests == []
    assert not cli.REQUEST_LOG.exists()


def test_hourly_limit_partway_keeps_details_and_a_later_run_continues(unsplash):
    save_raw(search_body(IDS))
    write_log(*spaced(35, newest=10, gap=1))

    message = fetch_fails(unsplash, fresh=False)

    assert "5 lookups are left" in message
    assert wait_seconds(message) > 3500
    assert len(unsplash.requests) == 15
    assert len(logged_times()) == 50
    assert list(saved_details()) == sorted(IDS[:15])

    unsplash.requests.clear()
    write_log(*spaced(50, newest=3601, gap=0))
    cli.fetch(False, unsplash.transport)

    assert unsplash.paths() == [f"/photos/{photo_id}" for photo_id in IDS[15:]]
    assert list(saved_details()) == sorted(IDS)


@pytest.mark.parametrize("status", [302, 401, 403, 429, 500])
def test_error_status_partway_stops_without_a_retry(unsplash, status):
    save_raw(search_body(IDS))
    unsplash.details[IDS[3]] = httpx.Response(status)

    message = fetch_fails(unsplash, fresh=False)

    assert str(status) in message
    assert "17 lookups are left" in message
    assert len(unsplash.requests) == len(logged_times()) == 4
    assert list(saved_details()) == sorted(IDS[:3])


def test_network_failure_partway_stops_without_a_retry(unsplash):
    save_raw(search_body(IDS))
    unsplash.error = httpx.ConnectError(f"failed with {FAKE_KEY}")

    message = fetch_fails(unsplash, fresh=False)

    assert "20 lookups are left" in message
    assert FAKE_KEY not in message
    assert len(unsplash.requests) == 1


def test_deleted_photo_does_not_block_the_others(unsplash, capsys):
    save_raw(search_body(IDS))
    unsplash.details[IDS[3]] = httpx.Response(404)

    cli.fetch(False, unsplash.transport)

    assert IDS[3] in capsys.readouterr().err
    assert len(unsplash.requests) == 20
    assert list(saved_details()) == sorted(set(IDS) - {IDS[3]})


@pytest.mark.parametrize("body", [b"not json", b"[]", b'{"errors": []}', b'{"id": "other"}'])
def test_invalid_detail_body_is_not_saved(unsplash, body):
    save_raw(search_body(IDS))
    unsplash.details[IDS[1]] = httpx.Response(200, content=body)

    assert "19 lookups are left" in fetch_fails(unsplash, fresh=False)

    assert list(saved_details()) == [IDS[0]]


def test_no_requests_remaining_stops_further_lookups(unsplash):
    save_raw(search_body(IDS))
    unsplash.details[IDS[1]] = detail_response(IDS[1], remaining="0")

    assert "18 lookups are left" in fetch_fails(unsplash, fresh=False)

    assert len(unsplash.requests) == 2
    assert list(saved_details()) == sorted(IDS[:2])


def test_no_requests_remaining_after_the_search_keeps_the_search(unsplash):
    body = search_body(IDS)
    unsplash.response = httpx.Response(200, content=body, headers={"X-Ratelimit-Remaining": "0"})

    assert "20 lookups are left" in fetch_fails(unsplash)

    assert len(unsplash.requests) == 1
    assert cli.RAW_FILE.read_bytes() == body


@pytest.mark.parametrize(
    ("photo_id", "remaining"), [(IDS[1], "1"), (IDS[1], "unknown"), (IDS[-1], "0")]
)
def test_remaining_count_that_does_not_stop_the_run(unsplash, photo_id, remaining):
    save_raw(search_body(IDS))
    unsplash.details[photo_id] = detail_response(photo_id, remaining)

    cli.fetch(False, unsplash.transport)

    assert len(saved_details()) == 20


@pytest.mark.parametrize("photo_id", ["../escape", "a/b", "a?b", "a.b", "a\\b", "ab\n", "", "a" * 65, None, 5])
def test_unsafe_photo_id_makes_no_request(unsplash, photo_id):
    save_raw(search_body([IDS[0], photo_id]))

    assert "unsafe id" in fetch_fails(unsplash, fresh=False)

    assert unsplash.requests == []
    assert saved_details() == {}


def test_no_file_contains_the_key(unsplash, tmp_path):
    unsplash.response = httpx.Response(200, content=search_body(IDS[:1]))
    cli.fetch(True, unsplash.transport)

    files = [path for path in tmp_path.rglob("*") if path.is_file()]
    assert {path.name for path in files} == {cli.RAW_FILE.name, cli.REQUEST_LOG.name, f"{IDS[0]}.json"}
    assert all(FAKE_KEY.encode() not in path.read_bytes() for path in files)
