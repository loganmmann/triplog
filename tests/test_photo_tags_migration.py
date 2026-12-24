"""Migration 0003 on databases that already hold photos and tags."""

import shutil

from conftest import add_test_boundaries
from test_tags import pull_photos

from triplog import tags
from triplog.db import connect
from triplog.migrate import MIGRATIONS_DIR, migrate

SCHEMAS = "('core', 'ops', 'raw')"


def snapshot_rows(db, skip=()):
    with connect(db, read_only=True) as c:
        names = c.execute(
            f"select table_schema || '.' || table_name from information_schema.tables "
            f"where table_type = 'BASE TABLE' and table_schema in {SCHEMAS} order by 1"
        ).fetchall()
        return {
            name: sorted(c.execute(f"select * from {name}").fetchall(), key=repr)
            for (name,) in names
            if name not in skip
        }


def snapshot_columns(db):
    with connect(db, read_only=True) as c:
        return c.execute(
            "select table_schema, table_name, column_name, ordinal_position, data_type, is_nullable, column_default "
            f"from information_schema.columns where table_schema in {SCHEMAS} order by all"
        ).fetchall()


def forget_0003(db):
    with connect(db) as c:
        c.execute("delete from ops.schema_migrations where migration_id = '0003_photo_tags'")


def tagged_db(bounded_db):
    pull_photos(bounded_db)
    tags.run(bounded_db)
    return bounded_db


def test_migrating_again_changes_nothing(bounded_db):
    db = tagged_db(bounded_db)
    rows, columns = snapshot_rows(db), snapshot_columns(db)
    assert migrate(db) == []
    assert snapshot_rows(db) == rows
    assert snapshot_columns(db) == columns


def test_rerunning_0003_keeps_the_schema_and_every_row(bounded_db):
    db = tagged_db(bounded_db)
    skip = ("ops.schema_migrations",)
    rows, columns = snapshot_rows(db, skip), snapshot_columns(db)
    forget_0003(db)
    assert migrate(db) == ["0003_photo_tags"]
    assert snapshot_rows(db, skip) == rows
    assert snapshot_columns(db) == columns


def test_0003_applies_alone_after_0002_and_0004(tmp_path):
    without_0003 = tmp_path / "migrations"
    without_0003.mkdir()
    for path in MIGRATIONS_DIR.glob("*.sql"):
        if "0003" not in path.name:
            shutil.copy(path, without_0003)
    db = tmp_path / "old.duckdb"
    assert migrate(db, directory=without_0003) == ["0002_v3_1_schema", "0004_add_eleven_cities"]
    with connect(db) as c:
        add_test_boundaries(c)
    pull_photos(db)
    skip = ("ops.schema_migrations",)
    rows = snapshot_rows(db, skip)
    assert migrate(db) == ["0003_photo_tags"]
    after = snapshot_rows(db, skip)
    assert {name: after[name] for name in rows} == rows
    assert after["core.photo_tags"] == []
