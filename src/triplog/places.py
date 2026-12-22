"""Place-name rules: what a photo's Unsplash location text says, ignoring case and accents."""

import unicodedata

VALIDATION_VERSION = 1

COUNTRY_NAMES = {"japan", "japon", "日本", "일본", "nippon", "nihon", "jpn", "jp"}

# Names too broad to be a specific place: countries, prefectures, and the target cities.
BROAD_NAMES = COUNTRY_NAMES | {
    "kyoto", "kyoto city", "kyoto-shi", "kyoto shi", "kyoto prefecture", "prefecture de kyoto",
    "kyoto pref", "kyoto fu",
    "osaka", "osaka city", "osaka-shi", "osaka shi", "osaka prefecture", "prefecture d'osaka", "osaka fu",
    "tokyo", "tokyo metropolis", "tokyo prefecture", "tokyo to",
    "京都", "京都市", "京都府", "大阪", "大阪市", "大阪府", "東京", "東京都",
    "교토", "교토시", "교토부", "오사카", "오사카시", "도쿄", "동경",
    "nagoya", "nagoya city", "nagoya-shi", "名古屋", "名古屋市",
    "hiroshima", "hiroshima city", "hiroshima-shi", "広島", "広島市",
    "nagasaki", "nagasaki city", "nagasaki-shi", "長崎", "長崎市",
    "naha", "naha city", "naha-shi", "那覇", "那覇市",
    "yokohama", "yokohama city", "yokohama-shi", "横浜", "横浜市",
    "kobe", "kobe city", "kobe-shi", "神戸", "神戸市",
    "kanazawa", "kanazawa city", "kanazawa-shi", "金沢", "金沢市",
    "sendai", "sendai city", "sendai-shi", "仙台", "仙台市",
    "sapporo", "sapporo city", "sapporo-shi", "札幌", "札幌市",
    "fukuoka", "fukuoka city", "fukuoka-shi", "福岡", "福岡市",
    "nara", "nara city", "nara-shi", "奈良", "奈良市",
}

# City names that identify one target city, for city-name-only photos.
CITY_NAMES = {
    "kyoto": {"kyoto", "kyoto city", "kyoto-shi", "kyoto shi", "京都", "京都市", "교토", "교토시"},
    "osaka": {"osaka", "osaka city", "osaka-shi", "osaka shi", "大阪", "大阪市", "오사카", "오사카시"},
    "tokyo": {"tokyo", "tokyo metropolis", "東京", "東京都", "도쿄", "동경"},
    "nagoya": {"nagoya", "nagoya city", "nagoya-shi", "名古屋", "名古屋市"},
    "hiroshima": {"hiroshima", "hiroshima city", "hiroshima-shi", "広島", "広島市"},
    "nagasaki": {"nagasaki", "nagasaki city", "nagasaki-shi", "長崎", "長崎市"},
    "naha": {"naha", "naha city", "naha-shi", "那覇", "那覇市"},
    "yokohama": {"yokohama", "yokohama city", "yokohama-shi", "横浜", "横浜市"},
    "kobe": {"kobe", "kobe city", "kobe-shi", "神戸", "神戸市"},
    "kanazawa": {"kanazawa", "kanazawa city", "kanazawa-shi", "金沢", "金沢市"},
    "sendai": {"sendai", "sendai city", "sendai-shi", "仙台", "仙台市"},
    "sapporo": {"sapporo", "sapporo city", "sapporo-shi", "札幌", "札幌市"},
    "fukuoka": {"fukuoka", "fukuoka city", "fukuoka-shi", "福岡", "福岡市"},
    "nara": {"nara", "nara city", "nara-shi", "奈良", "奈良市"},
}


def fold(text: str | None) -> str | None:
    if text is None:
        return None
    folded = " ".join(unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower().split())
    if folded:
        return folded
    # Non-Latin text (Japanese, Korean): keep it, without accents.
    return " ".join(unicodedata.normalize("NFKC", text).lower().split()) or None


def clean(text) -> str | None:
    if not isinstance(text, str):
        return None
    return text.strip() or None


def is_sample_id(photo_id: str) -> bool:
    return photo_id.upper().startswith("SAMPLE")


def usable_coordinates(lat, lon) -> bool:
    try:
        lat, lon = float(lat), float(lon)
    except (TypeError, ValueError):
        return False
    return -90 <= lat <= 90 and -180 <= lon <= 180 and not (lat == 0 and lon == 0)


def name_parts(name: str | None) -> list[str]:
    if not name:
        return []
    parts = []
    for part in name.replace("、", ",").replace("，", ",").split(","):
        folded = fold(part)
        if folded:
            parts.append(folded)
    return parts


def classify_text(name: str | None, city: str | None, country: str | None) -> str:
    """'none', 'country_only', 'city_only' or 'specific'."""
    name, city, country = clean(name), clean(city), clean(country)
    if not (name or city or country):
        return "none"
    broad = {fold(b) for b in BROAD_NAMES} | {f for f in (fold(city), fold(country)) if f}
    parts = name_parts(name)
    if any(part not in broad for part in parts):
        return "specific"
    everything = parts + [f for f in (fold(city), fold(country)) if f]
    countries = {fold(c) for c in COUNTRY_NAMES}
    if all(part in countries for part in everything):
        return "country_only"
    return "city_only"


def named_target_city(name: str | None, city: str | None) -> str | None:
    """The target city named in the location text, if exactly one is named."""
    found = set()
    for part in name_parts(name) + ([fold(city)] if clean(city) else []):
        for city_id, names in CITY_NAMES.items():
            if part in {fold(n) for n in names}:
                found.add(city_id)
    return found.pop() if len(found) == 1 else None


def location_status(name, city, country, has_coordinates: bool) -> str:
    """The current dbt filter status, for core.photos.location_status."""
    kind = classify_text(name, city, country)
    specific = kind == "specific"
    if has_coordinates and specific:
        return "coordinates_and_place_name"
    if has_coordinates:
        return "coordinates_only"
    if specific:
        return "place_name_only"
    if kind in ("country_only", "city_only"):
        return "city_or_country_only"
    return "no_location"
