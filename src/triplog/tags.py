"""Tag photos from their saved Unsplash detail responses: time of day and six subjects."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

from triplog.db import DEFAULT_DATABASE, connect, table_exists

RULES_VERSION = "tags_v1"

SOURCES = ("tags", "description", "alt_description")
SUBJECTS = ("temples_shrines", "streets", "nature_blossoms", "architecture", "people", "food")

NIGHT_WORDS = ["night", "nights", "nighttime", "night time", "nightlife", "night life", "after dark", "midnight"]
NIGHT_REMOVED_PHRASES = ["midnight in paris"]

GOLDEN_HOUR_WORDS = [
    "golden hour", "sunset", "sunsets", "sunrise", "sunrises", "dusk", "twilight", "blue hour",
    "evening sky", "evening", "magic hour",
]

TEMPLE_WORDS = [
    "temple", "temples", "shrine", "shrines", "pagoda", "pagodas", "torii", "buddhist", "buddhism", "budism",
    "worship", "jinja", "taisha", "dera", "inari", "kinkaku", "kinkakuji", "sensoji", "senso ji",
    "meiji jingu", "hachiman",
]
CASTLE_WORDS = ["castle", "castles"]
OWN_TEMPLE_WORDS = ["temple", "temples", "shrine", "shrines", "dera", "jinja"]
CASTLE_IGNORED = {("alt_description", "temple"), ("alt_description", "temples"), ("alt_description", "pagoda"),
                 ("tags", "pagoda")}

STREET_WORDS = [
    "street", "streets", "streetscape", "alley", "alleys", "alleyway", "alleyways", "sidewalk", "sidewalks",
    "crosswalk", "crossing", "crossroad", "intersection", "road", "roads", "cobblestone street", "lane",
    "downtown street",
]

NATURE_WORDS = [
    "nature", "blossom", "blossoms", "bloom", "blooming", "sakura", "cherry", "cherry blossom", "cherry blossoms",
    "flower", "flowers", "floral", "garden", "gardens", "forest", "bamboo", "tree", "trees", "park", "leaf",
    "leaves", "maple", "momiji", "autumn leaves", "fall leaves", "pond", "lake", "woodland", "vegetation",
    "evergreen", "wisteria", "moss", "mountain", "mountains",
    "canal", "canals", "river", "rivers", "water", "waterfront", "waterway", "moat", "boat", "boats",
]

ARCHITECTURE_WORDS = [
    "architecture", "architectural", "traditional architecture", "japanese architecture", "ancient architecture",
    "tower", "towers", "tokyo tower", "castle", "castles", "osaka castle", "japanese castle", "landmark",
    "landmarks", "iconic landmark", "sign", "signs", "signage", "signages", "billboard", "billboards",
    "neon sign", "neon signs", "skyscraper", "skyscrapers",
]

PEOPLE_RULES = [
    (["woman", "women", "man", "men", "girl", "girls"], ("description", "alt_description")),
    (["geisha", "geishas", "maiko", "kimono"], ("tags", "description", "alt_description")),
    (["people", "person", "persons", "crowd", "crowds"], ("description", "alt_description")),
    (["crowded"], ("alt_description",)),
]

FOOD_WORDS = [
    "food", "foods", "foodie", "ramen", "sushi", "sashimi", "noodle", "noodles", "dish", "meal", "restaurant",
    "restaurants", "cuisine", "okonomiyaki", "teppanyaki", "omelette", "street food", "cooking", "chef",
    "izakaya", "yakitori",
]

DECISION_ORDER = [
    "time of day: night if any night word matches; else golden_hour if any golden hour word matches; else daylight",
    "temples and shrines: castle exception drops alt-text temple/temples/pagoda and tag pagoda",
    "people: source rules as listed",
]


def rules_sha256() -> str:
    payload = {
        "night": NIGHT_WORDS, "night_removed": NIGHT_REMOVED_PHRASES, "golden_hour": GOLDEN_HOUR_WORDS,
        "temples_shrines": TEMPLE_WORDS, "castle": CASTLE_WORDS, "own_temple": OWN_TEMPLE_WORDS,
        "castle_ignored": sorted(CASTLE_IGNORED), "streets": STREET_WORDS, "nature_blossoms": NATURE_WORDS,
        "architecture": ARCHITECTURE_WORDS, "people": PEOPLE_RULES, "food": FOOD_WORDS, "order": DECISION_ORDER,
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()


_NOT_KEPT = re.compile(r"[^a-z0-9' ]+")
_SPACES = re.compile(r"\s+")


def prepare(text: str | None) -> str:
    value = (text or "").lower().replace("\u2019", "'").replace("\u2018", "'")
    value = _NOT_KEPT.sub(" ", value)
    return " " + _SPACES.sub(" ", value).strip() + " "


def sources_from_detail(detail: dict) -> dict[str, str]:
    """The three prepared sources. Each tag title is prepared on its own, so no phrase spans two tags."""
    titles = []
    for tag in detail.get("tags") or []:
        title = tag.get("title") if isinstance(tag, dict) else tag
        if isinstance(title, str):
            titles.append(prepare(title).strip())
    return {
        "tags": " " + " ".join(t for t in titles if t) + " ",
        "description": prepare(detail.get("description")),
        "alt_description": prepare(detail.get("alt_description")),
    }


def input_sha256(sources: dict[str, str]) -> str:
    joined = "\x1f".join(sources[name] for name in SOURCES)
    return hashlib.sha256(joined.encode("utf-8")).hexdigest()


def _matches(text: str, word: str) -> bool:
    return f" {word} " in text


def find(sources: dict[str, str], words: list[str], fields=SOURCES, remove: tuple[str, ...] = ()) -> list[tuple[str, str]]:
    found = []
    for field in fields:
        text = sources[field]
        for phrase in remove:
            text = text.replace(f" {phrase} ", " ")
        for word in words:
            if _matches(text, word):
                found.append((field, word))
    return found


def classify(sources: dict[str, str]) -> dict:
    matches: list[tuple[str, str, str]] = []

    night = find(sources, NIGHT_WORDS, remove=tuple(NIGHT_REMOVED_PHRASES))
    golden = find(sources, GOLDEN_HOUR_WORDS)
    matches += [("night", f, w) for f, w in night]
    matches += [("golden_hour", f, w) for f, w in golden]
    if night:
        time_of_day = "night"
    elif golden:
        time_of_day = "golden_hour"
    else:
        time_of_day = "daylight"

    temples = find(sources, TEMPLE_WORDS)
    castle = any(_matches(sources[f], w) for f in ("tags", "description") for w in CASTLE_WORDS)
    own_temple = any(_matches(sources[f], w) for f in ("tags", "description") for w in OWN_TEMPLE_WORDS)
    if castle and not own_temple:
        temples = [m for m in temples if m not in CASTLE_IGNORED]

    subjects = {
        "temples_shrines": temples,
        "streets": find(sources, STREET_WORDS),
        "nature_blossoms": find(sources, NATURE_WORDS),
        "architecture": find(sources, ARCHITECTURE_WORDS),
        "people": [m for words, fields in PEOPLE_RULES for m in find(sources, words, fields)],
        "food": find(sources, FOOD_WORDS),
    }
    for subject, found in subjects.items():
        matches += [(subject, f, w) for f, w in found]

    return {
        "time_of_day": time_of_day,
        "time_of_day_is_default": time_of_day == "daylight",
        **{f"is_{s}": bool(subjects[s]) for s in SUBJECTS},
        "matches": sorted(set(matches)),
    }


TAG_COLUMNS = ["time_of_day", "time_of_day_is_default"] + [f"is_{s}" for s in SUBJECTS]


def plan(connection, retag_all: bool = False) -> dict:
    photos = connection.execute(
        """select p.photo_id, p.detail_response_id, r.body
           from core.photos p
           left join raw.api_responses r on r.response_id = p.detail_response_id
           where p.detail_status = 'saved'
           order by p.photo_id"""
    ).fetchall()
    pending = connection.execute(
        "select count(*) from core.photos where detail_status <> 'saved' or detail_status is null"
    ).fetchone()[0]
    stored = {
        row[0]: row[1:]
        for row in connection.execute(
            "select photo_id, source_response_id, input_sha256, rules_version from core.photo_tags"
        ).fetchall()
    }
    writes, unchanged, missing_body = [], 0, []
    results = {}
    for photo_id, response_id, body in photos:
        if response_id is None or body is None:
            missing_body.append(photo_id)
            continue
        sources = sources_from_detail(json.loads(body))
        result = classify(sources)
        digest = input_sha256(sources)
        results[photo_id] = result
        old = stored.get(photo_id)
        if retag_all or old is None or old != (response_id, digest, RULES_VERSION):
            writes.append((photo_id, response_id, digest, result))
        else:
            unchanged += 1
    return {
        "saved_detail_photos": len(photos),
        "pending_detail_photos": pending,
        "writes": writes,
        "unchanged": unchanged,
        "missing_detail_body": missing_body,
        "results": results,
        "stored_rows": len(stored),
        "orphan_tag_rows": sorted(set(stored) - {p[0] for p in photos}),
    }


def apply(connection, computed: dict) -> None:
    digest = rules_sha256()
    connection.execute("begin")
    try:
        connection.execute(
            """insert into ops.tag_rules (rules_version, rules_sha256, description)
               select ?, ?, ? where not exists (select 1 from ops.tag_rules where rules_version = ?)""",
            [RULES_VERSION, digest, "Time of day and six subjects from saved Unsplash detail text", RULES_VERSION],
        )
        stored_digest = connection.execute(
            "select rules_sha256 from ops.tag_rules where rules_version = ?", [RULES_VERSION]
        ).fetchone()[0]
        if stored_digest != digest:
            raise RuntimeError(
                f"The keyword lists differ from the ones stored for {RULES_VERSION}. "
                "Give the changed rules a new rules version."
            )
        for photo_id, response_id, input_digest, result in computed["writes"]:
            connection.execute("delete from core.photo_tag_matches where photo_id = ?", [photo_id])
            connection.execute("delete from core.photo_tags where photo_id = ?", [photo_id])
            connection.execute(
                f"""insert into core.photo_tags
                   (photo_id, {", ".join(TAG_COLUMNS)}, rules_version, source_response_id, input_sha256)
                   values (?, {", ".join("?" for _ in TAG_COLUMNS)}, ?, ?, ?)""",
                [photo_id, *[result[c] for c in TAG_COLUMNS], RULES_VERSION, response_id, input_digest],
            )
            if result["matches"]:
                connection.executemany(
                    "insert into core.photo_tag_matches (photo_id, tag, source_field, keyword) values (?, ?, ?, ?)",
                    [[photo_id, tag, field, word] for tag, field, word in result["matches"]],
                )
        connection.execute("commit")
    except Exception:
        connection.execute("rollback")
        raise


def summarize(connection, computed: dict, dry_run: bool) -> dict:
    cities = [row[0] for row in connection.execute("select city_id from core.cities order by pull_order").fetchall()]
    tod = {c: {"daylight": 0, "golden_hour": 0, "night": 0} for c in cities}
    subj = {c: {s: 0 for s in SUBJECTS} | {"none": 0} for c in cities}
    if dry_run:
        rows = connection.execute("select photo_id, city_id from core.map_photos").fetchall()
        for photo_id, city in rows:
            r = computed["results"].get(photo_id)
            if r is None or city not in tod:
                continue
            tod[city][r["time_of_day"]] += 1
            on = [s for s in SUBJECTS if r[f"is_{s}"]]
            for s in on:
                subj[city][s] += 1
            if not on:
                subj[city]["none"] += 1
        basis = "computed (dry run)"
    else:
        for city, value, n in connection.execute(
            "select city_id, time_of_day, count(*) from core.map_photos group by all"
        ).fetchall():
            if city in tod and value in tod[city]:
                tod[city][value] += n
        for city in cities:
            for s in SUBJECTS:
                subj[city][s] = connection.execute(
                    f"select count(*) from core.map_photos where city_id = ? and is_{s}", [city]
                ).fetchone()[0]
            subj[city]["none"] = connection.execute(
                "select count(*) from core.map_photos where city_id = ? and not ("
                + " or ".join(f"is_{s}" for s in SUBJECTS) + ")", [city]
            ).fetchone()[0]
        basis = "stored in core.map_photos"
    total_tod = {v: sum(tod[c][v] for c in cities) for v in ("daylight", "golden_hour", "night")}
    total_subj = {k: sum(subj[c][k] for c in cities) for k in list(SUBJECTS) + ["none"]}
    return {
        "map_photo_counts_basis": basis,
        "map_time_of_day": tod | {"total": total_tod},
        "map_subjects": subj | {"total": total_subj},
    }


def run(database: Path, dry_run: bool = False, retag_all: bool = False) -> dict:
    with connect(database, read_only=dry_run) as connection:
        if not table_exists(connection, "core", "photo_tags"):
            raise SystemExit("The photo tags tables are missing. Run 'uv run python -m triplog.migrate' first.")
        computed = plan(connection, retag_all)
        if not dry_run:
            apply(connection, computed)
        report = {
            "database": Path(database).as_posix(),
            "dry_run": dry_run,
            "rules_version": RULES_VERSION,
            "saved_detail_photos": computed["saved_detail_photos"],
            "pending_detail_photos": computed["pending_detail_photos"],
            "photos_to_write" if dry_run else "photos_written": len(computed["writes"]),
            "photos_unchanged": computed["unchanged"],
            "tag_rows_before": computed["stored_rows"],
        }
        if computed["missing_detail_body"]:
            report["saved_but_detail_missing"] = computed["missing_detail_body"]
        if computed["orphan_tag_rows"]:
            report["tag_rows_without_saved_detail"] = computed["orphan_tag_rows"]
        if not dry_run:
            report["tag_rows_after"] = connection.execute("select count(*) from core.photo_tags").fetchone()[0]
            report["match_rows_after"] = connection.execute("select count(*) from core.photo_tag_matches").fetchone()[0]
        report.update(summarize(connection, computed, dry_run))
    return report


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="triplog-tags", description="tag photos from saved detail responses")
    parser.add_argument("--database", type=Path, default=DEFAULT_DATABASE)
    parser.add_argument("--dry-run", action="store_true", help="report what would be written; write nothing")
    parser.add_argument("--all", action="store_true", help="retag every photo with a saved detail")
    arguments = parser.parse_args(argv)
    print(json.dumps(run(arguments.database, arguments.dry_run, arguments.all), indent=2, default=str))


if __name__ == "__main__":
    sys.exit(main())
