"""Database connections for the v3.1 data layer."""

from pathlib import Path

import duckdb

DEFAULT_DATABASE = Path("data/triplog.duckdb")
# Fallback copy of the spatial extension, used only if INSTALL cannot download it.
CACHED_EXTENSIONS = Path("/workspace/triplog-proposals/scratch/duckdb_ext")


def connect(database: Path | str, read_only: bool = False) -> duckdb.DuckDBPyConnection:
    """Open a database with the spatial extension loaded and [lon, lat] axis order."""
    connection = duckdb.connect(str(database), read_only=read_only)
    try:
        connection.execute("load spatial")
    except duckdb.Error:
        try:
            connection.execute("install spatial")
        except duckdb.Error:
            if not CACHED_EXTENSIONS.is_dir():
                raise
            connection.execute(f"set extension_directory = '{CACHED_EXTENSIONS.as_posix()}'")
            connection.execute("install spatial")
        connection.execute("load spatial")
    # DuckDB 2.0 assumes [lat, lon] unless told otherwise; the schema stores ST_Point(lon, lat).
    connection.execute("set geometry_always_xy = true")
    return connection


def table_exists(connection: duckdb.DuckDBPyConnection, schema: str, table: str) -> bool:
    return (
        connection.execute(
            "select count(*) from information_schema.tables where table_schema = ? and table_name = ?",
            [schema, table],
        ).fetchone()[0]
        > 0
    )
