"""Apply the SQL migrations in migrations/ once each, recording them in ops.schema_migrations.

Every migration only adds objects (create ... if not exists, create or replace view,
seed inserts that skip existing rows), so running the runner twice changes nothing.
"""

import argparse
import sys
from pathlib import Path

from triplog.db import DEFAULT_DATABASE, connect

MIGRATIONS_DIR = Path(__file__).resolve().parents[2] / "migrations"

CREATE_BOOKKEEPING = """
create schema if not exists ops;
create table if not exists ops.schema_migrations (
    migration_id  varchar primary key,
    description   varchar not null,
    applied_at    timestamptz not null default current_timestamp,
    applied_by    varchar
);
"""


def migration_files(directory: Path = MIGRATIONS_DIR) -> list[Path]:
    return sorted(directory.glob("[0-9][0-9][0-9][0-9]_*.sql"))


def applied_migrations(connection) -> set[str]:
    return {row[0] for row in connection.execute("select migration_id from ops.schema_migrations").fetchall()}


def migrate(database: Path | str = DEFAULT_DATABASE, directory: Path = MIGRATIONS_DIR, applied_by: str = "triplog migrate") -> list[str]:
    """Apply pending migrations in file-name order. Returns the ids applied now."""
    applied_now = []
    with connect(database) as connection:
        connection.execute(CREATE_BOOKKEEPING)
        done = applied_migrations(connection)
        for path in migration_files(directory):
            migration_id = path.stem
            if migration_id in done:
                continue
            sql = path.read_text(encoding="utf-8")
            description = next(
                (line.lstrip("- ").strip() for line in sql.splitlines() if line.startswith("--")), migration_id
            )
            connection.execute("begin")
            try:
                connection.execute(sql)
                connection.execute(
                    "insert into ops.schema_migrations (migration_id, description, applied_by) values (?, ?, ?)",
                    [migration_id, description[:500], applied_by],
                )
                connection.execute("commit")
            except Exception:
                connection.execute("rollback")
                raise
            applied_now.append(migration_id)
    return applied_now


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="triplog-migrate", description="apply pending v3.1 migrations")
    parser.add_argument("--database", type=Path, default=DEFAULT_DATABASE)
    arguments = parser.parse_args(argv)
    applied = migrate(arguments.database)
    if applied:
        print(f"Applied: {', '.join(applied)} to {arguments.database.as_posix()}")
    else:
        print(f"No pending migrations for {arguments.database.as_posix()}")


if __name__ == "__main__":
    sys.exit(main())
