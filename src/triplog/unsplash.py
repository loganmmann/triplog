from dataclasses import dataclass

import httpx

API_URL = "https://api.unsplash.com"


class UnsplashError(Exception):
    pass


class PhotoNotFound(UnsplashError):
    pass


@dataclass(frozen=True)
class ApiResponse:
    body: bytes
    requests_remaining: int | None


def open_client(access_key: str, transport: httpx.BaseTransport | None = None) -> httpx.Client:
    return httpx.Client(
        base_url=API_URL,
        headers={"Authorization": f"Client-ID {access_key}", "Accept-Version": "v1"},
        transport=transport,
        timeout=30,
        follow_redirects=False,
    )


def search_photos(client: httpx.Client, query: str, per_page: int) -> ApiResponse:
    return send_get(client, "/search/photos", {"query": query, "per_page": per_page})


def get_photo(client: httpx.Client, photo_id: str) -> ApiResponse:
    return send_get(client, f"/photos/{photo_id}")


def send_get(client: httpx.Client, path: str, params: dict | None = None) -> ApiResponse:
    """Make one request, with no retry."""
    try:
        response = client.get(path, params=params)
    except httpx.HTTPError as error:
        raise UnsplashError(f"Unsplash request failed: {type(error).__name__}.") from None

    if response.status_code in (403, 429):
        raise UnsplashError(
            f"Unsplash returned HTTP {response.status_code}. The hourly rate limit is probably used up. "
            "Wait an hour before you try again. If it still fails, check the permissions of your access key."
        )
    if response.status_code != 200:
        error_type = PhotoNotFound if response.status_code == 404 else UnsplashError
        raise error_type(
            f"Unsplash returned HTTP {response.status_code} {response.reason_phrase}".rstrip() + "."
        )

    remaining = response.headers.get("X-Ratelimit-Remaining", "")
    return ApiResponse(
        body=response.content,
        requests_remaining=int(remaining) if remaining.isdecimal() else None,
    )
