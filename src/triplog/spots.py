"""Leader clustering of exact locations into spots (50 m by default), with fixed anchors.

Only exact locations without a spot are considered, in the order they were first stored,
then location_id. A location joins the nearest spot in its city whose anchor is within the
radius (ties go to the lowest spot_id), or starts a new spot at its own point. Existing
assignments and anchors are never changed, even if the radius setting changes later.
"""


def assign_spots(connection, run_id: int | None = None) -> int:
    todo = connection.execute(
        """select l.location_id, l.city_id, l.latitude, l.longitude, ci.spot_radius_m
           from core.locations l join core.cities ci on ci.city_id = l.city_id
           where not l.is_approximate and l.spot_id is null
           order by l.created_at, l.location_id"""
    ).fetchall()
    for location_id, city_id, lat, lon, radius in todo:
        near = connection.execute(
            """select spot_id, ST_Distance_Sphere(anchor_geom, ST_Point(?, ?)) as d
               from core.spots
               where city_id = ? and ST_Distance_Sphere(anchor_geom, ST_Point(?, ?)) <= ?
               order by d, spot_id limit 1""",
            [lon, lat, city_id, lon, lat, radius],
        ).fetchall()
        if near:
            spot_id, distance = near[0]
        else:
            spot_id = connection.execute(
                """insert into core.spots (city_id, anchor_location_id, anchor_latitude, anchor_longitude,
                       anchor_geom, radius_m, created_run_id)
                   values (?, ?, ?, ?, ST_Point(?, ?), ?, ?) returning spot_id""",
                [city_id, location_id, lat, lon, lon, lat, radius, run_id],
            ).fetchone()[0]
            distance = 0.0
        connection.execute(
            """update core.locations set spot_id = ?, spot_distance_m = ?, spot_assigned_at = now()
               where location_id = ? and spot_id is null""",
            [spot_id, distance, location_id],
        )
    return len(todo)
