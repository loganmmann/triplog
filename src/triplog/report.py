from pathlib import Path

import duckdb

TOTALS = """
select
    (select count(*) from photos_classified) as pulled,
    (select count(*) from photos_with_location) as passed,
    (select count(detail_file) from photos_classified) as looked_up
"""

BREAKDOWN = """
select has_real_location, location_status, count(*) as photos
from photos_classified
group by all
order by has_real_location desc, photos desc, location_status
"""

SOURCES = "select distinct source_file from photos_classified order by source_file"

DETAIL_FOLDERS = """
select distinct regexp_replace(detail_file, '/[^/]*$', '') as folder
from photos_classified
where detail_file is not null
order by folder
"""


def build_report(database: Path) -> str:
    with duckdb.connect(str(database), read_only=True) as connection:
        pulled, passed, looked_up = connection.execute(TOTALS).fetchone()
        breakdown = connection.execute(BREAKDOWN).fetchall()
        sources = [source for (source,) in connection.execute(SOURCES).fetchall()]
        folders = [folder for (folder,) in connection.execute(DETAIL_FOLDERS).fetchall()]

    lines = [
        f"Source: {', '.join(sources) or 'none'}",
        f"Details: {looked_up} of {pulled} photos, from {', '.join(folders) or 'none'}",
        f"Photos pulled:  {pulled:>4}",
        f"Passed filter:  {passed:>4}",
        f"Dropped:        {pulled - passed:>4}",
    ]
    for heading, kept in (("Why photos passed", True), ("Why photos were dropped", False)):
        lines += ["", heading]
        lines += [
            f"  {status:<28}{photos:>4}"
            for has_real_location, status, photos in breakdown
            if has_real_location == kept
        ]
    return "\n".join(lines)
