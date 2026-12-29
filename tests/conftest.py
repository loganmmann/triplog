import importlib.util
import shutil
from pathlib import Path

import pytest

from triplog.boundaries import load_boundaries
from triplog.migrate import migrate

REPO = Path(__file__).resolve().parents[1]
NOMINATIM_FIXTURES = REPO / "tests" / "fixtures" / "nominatim"


def web_script(name):
    spec = importlib.util.spec_from_file_location(name, REPO / "web-shaded" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def box(lat_min, lat_max, lon_min, lon_max):
    return {
        "type": "Polygon",
        "coordinates": [[
            [lon_min, lat_min], [lon_max, lat_min], [lon_max, lat_max], [lon_min, lat_max], [lon_min, lat_min],
        ]],
    }


# Simple test boxes, not real boundaries: Kyoto, Osaka, Tokyo.
TEST_BOXES = {
    "kyoto": (box(34.8, 35.4, 135.5, 135.9), 35.0116, 135.7681),
    "osaka": (box(34.4, 34.79, 135.3, 135.6), 34.6937, 135.5023),
    "tokyo": (box(35.5, 35.9, 139.5, 140.0), 35.6895, 139.6917),
}


def add_test_boundaries(connection):
    import json

    for city_id, (geom, lat, lon) in TEST_BOXES.items():
        connection.execute(
            """update core.cities set boundary = ST_Multi(ST_GeomFromGeoJSON(?)),
                   boundary_source = 'nominatim_polygon', center_latitude = ?, center_longitude = ?
               where city_id = ?""",
            [json.dumps(geom), lat, lon, city_id],
        )


@pytest.fixture
def migrated_db(tmp_path):
    database = tmp_path / "test.duckdb"
    migrate(database)
    return database


@pytest.fixture
def bounded_db(migrated_db):
    from triplog.db import connect

    with connect(migrated_db) as connection:
        add_test_boundaries(connection)
    return migrated_db


@pytest.fixture
def fourteen_city_db(migrated_db):
    load_boundaries(migrated_db, from_dir=NOMINATIM_FIXTURES)
    return migrated_db


@pytest.fixture
def sample_dir():
    return REPO / "data" / "sample"
