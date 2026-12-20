import json
import math
from datetime import UTC, datetime, timedelta
from pathlib import Path

WINDOW = timedelta(hours=1)
MAX_REQUESTS_PER_WINDOW = 50


class RequestRefused(Exception):
    pass


def record_request(log_file: Path, now: datetime) -> None:
    """Log a request that is about to be sent, or raise RequestRefused if the hourly limit is reached."""
    recent = sorted(time for time in read_request_times(log_file) if now - time < WINDOW)
    if len(recent) >= MAX_REQUESTS_PER_WINDOW:
        allowed_at = recent[-MAX_REQUESTS_PER_WINDOW] + WINDOW
        wait = math.ceil((allowed_at - now).total_seconds())
        raise RequestRefused(
            f"{len(recent)} requests were made in the past hour, and the limit is "
            f"{MAX_REQUESTS_PER_WINDOW}. Try again in {wait} seconds."
        )

    log_file.parent.mkdir(parents=True, exist_ok=True)
    partial_file = log_file.with_suffix(".partial")
    partial_file.write_text(
        json.dumps([time.isoformat() for time in [*recent, now]], indent=2), encoding="utf-8"
    )
    partial_file.replace(log_file)


def read_request_times(log_file: Path) -> list[datetime]:
    if not log_file.exists():
        return []
    try:
        return [
            datetime.fromisoformat(text).astimezone(UTC)
            for text in json.loads(log_file.read_text(encoding="utf-8"))
        ]
    except (ValueError, TypeError):
        raise RequestRefused(
            f"{log_file.as_posix()} is damaged, so recent requests cannot be counted. "
            "Delete it once an hour has passed since your last request."
        ) from None
