-- TripLog proposed DuckDB schema, VERSION 3.1 (proposal only, NOT applied anywhere).
-- v3.1 = v3 plus two small fixes from a review (see decision-log-v3.1.md):
--   * the render view uses only the scoring method (and version, if set) named in
--     ops.render_settings, instead of max(quality_score) across all methods
--   * the comment on validation_status 'usable' now says "eligible to render"
-- schema-proposed-v3.sql, the version Logan approved, is left unchanged.
-- Author: Logan Mann, 2026-12-20. Revised after Logan's second voice call.
-- Builds on schema-proposed-v2.sql, which is left unchanged, as is v1.
--
-- Changes from v2 (see decision-log-v3.md):
--   * approximate photos (city-centre pins, including city-name-only photos) now COUNT
--     toward the city's 100, but still not toward the 10-per-spot cap
--   * a spot is a radius cluster (default 50 m, core.cities.spot_radius_m), not exact
--     coordinates; core.spots holds stable spots with fixed anchors
--   * the map renders only the top 10 photos per spot and at most 100 per city;
--     the rest are stored but hidden (core.map_photos vs core.hidden_photos)
--   * SET geometry_always_xy = true, needed by ST_Distance_Sphere in DuckDB 2.0
--
-- Changes from v1 (see decision-log.md):
--   * target: exactly 100 counted photos per city, for now (core.cities.target_usable_photos)
--   * per-spot cap: 10 counted photos per spot (core.cities.max_photos_per_spot), raised from 5
--   * spot = the same location: same location_id, i.e. coordinates rounded to 6 decimals
--     (core.locations.spot_key)
--   * approximate photos are shown at the city centre, marked approximate, and count
--     toward neither the target nor the cap (core.photo_target_status.counts_toward_target)
--   * city-name-only photos are treated as approximate at the city centre
--     (INFERRED from the end-of-call summary; Logan to confirm)
--   * a photo's city comes from its coordinates; the search that found it is provenance only
--     (core.photos.assigned_city_id, city_assignment_method)
--   * quality score for later grading: core.photo_grades (history) + core.photo_current_grade
--   * the job stops once Kyoto, Osaka and Tokyo each reach 100 counted photos
--
-- Tested on a scratch database with DuckDB 2.0.1 (the version pinned in uv.lock).
-- DuckDB 2.0.1 notes that shaped this file:
--   * no IDENTITY columns: surrogate keys use sequences + nextval
--   * foreign keys cannot use ON DELETE/UPDATE CASCADE; deletes are refused while referenced
--   * foreign keys, CHECK, UNIQUE and PRIMARY KEY are enforced
--   * foreign keys cannot point at a table in another schema, so links that cross
--     schemas (ops/raw -> core, ops -> raw) are plain columns, checked by dbt
--     relationship tests instead
--   * NEW IN V2: DuckDB 2.0.1 refuses to UPDATE a row while another table's foreign
--     key references it, even when the key itself does not change (tested on a scratch
--     database). That breaks upserts of photos once photo_discoveries or photo_grades
--     point at them, and blocks changing a city's target or cap. So v2 declares no
--     foreign keys inside core; every link is a plain column checked by dbt
--     relationship tests. ops.api_requests.run_id -> ops.pull_runs is kept, because
--     updating a run row was tested and works.
--   * geometry columns and RTREE indexes need the spatial extension (LOAD spatial)
--
-- Layers:
--   raw      append-only copies of every API response, plus the legacy raw.unsplash_photos
--   staging  dbt views that flatten and clean raw (built by dbt, not created here)
--   core     curated photos, places, districts, cities; what the map reads
--   ops      scheduler state: cities to pull, runs, every request, geocode cache, migrations
--
-- Nothing here drops or rewrites existing data. See proposal.md, "Migration plan".

------------------------------------------------------------------------------
-- 0. Setup
------------------------------------------------------------------------------
install spatial;   -- downloads the free extension once; skipped if already installed
load spatial;
-- DuckDB 2.0 assumes [latitude, longitude] axis order unless this is set. Every point in
-- this schema is built as ST_Point(longitude, latitude), so force [x, y] = [lon, lat].
set geometry_always_xy = true;

create schema if not exists raw;
create schema if not exists core;
create schema if not exists ops;

create sequence if not exists raw.seq_api_response start 1;
create sequence if not exists ops.seq_pull_run start 1;
create sequence if not exists ops.seq_api_request start 1;
create sequence if not exists ops.seq_geocode start 1;
create sequence if not exists core.seq_location start 1;
create sequence if not exists core.seq_photo_grade start 1;
create sequence if not exists core.seq_spot start 1;

------------------------------------------------------------------------------
-- 1. Reference data: cities and districts
------------------------------------------------------------------------------

-- One row per city we search for. Holds the target count and the city boundary,
-- so "is this photo in Kyoto?" is answered by geometry, not by the place-name text.
create table if not exists core.cities (
    city_id              varchar primary key,          -- 'kyoto', 'osaka', 'tokyo'
    name_en              varchar not null,
    name_ja              varchar,
    country_code         varchar not null default 'JP',
    search_query         varchar not null,             -- city name sent to Unsplash, never 'Japan'
    pull_order           integer not null unique check (pull_order > 0),
    target_usable_photos integer not null default 100 check (target_usable_photos > 0),  -- Logan: 100 per city, for now
    max_photos_per_spot  integer not null default 10 check (max_photos_per_spot > 0),    -- Logan: 10 (raised from 5)
    -- Spot clustering radius in metres. Logan chose radius clustering; 50 m is inferred
    -- from a garbled reply ("Neil Chu radius") and Logan can change it.
    spot_radius_m        double not null default 50 check (spot_radius_m > 0),
    -- Where approximate photos are pinned. Filled from OSM (boundary centroid or the
    -- city's centre point); may differ from Unsplash's shared point 35.011564, 135.768149.
    center_latitude      double check (center_latitude between -90 and 90),
    center_longitude     double check (center_longitude between -180 and 180),
    osm_type             varchar check (osm_type in ('relation', 'way', 'node')),
    osm_id               bigint,
    boundary             geometry,                     -- WGS84 (EPSG:4326) multipolygon
    boundary_source      varchar check (boundary_source in ('nominatim_polygon', 'overpass', 'geofabrik_extract')),
    boundary_fetched_at  timestamptz,
    unique (osm_type, osm_id),
    check (boundary is null or boundary_source is not null),
    check ((center_latitude is null) = (center_longitude is null))
);

-- Districts (in Kyoto and Osaka the wards, 区; in Tokyo the 23 special wards).
-- Replaces the hand-typed core.locations.region from the draft.
create table if not exists core.districts (
    district_id     varchar primary key,               -- e.g. 'kyoto-shimogyo'
    city_id         varchar not null,
    name_en         varchar not null,                  -- 'Shimogyō Ward'
    name_ja         varchar,                           -- '下京区'
    osm_type        varchar not null check (osm_type in ('relation', 'way')),
    osm_id          bigint not null,
    admin_level     integer,
    boundary        geometry not null,                 -- WGS84 multipolygon
    boundary_source varchar not null check (boundary_source in ('nominatim_polygon', 'overpass', 'geofabrik_extract')),
    fetched_at      timestamptz not null default current_timestamp,
    unique (osm_type, osm_id)
);
create index if not exists districts_boundary_rtree on core.districts using rtree (boundary);

------------------------------------------------------------------------------
-- 2. Places on the map
------------------------------------------------------------------------------

-- One row per pin. Photos that resolve to the same point share one location row.
create table if not exists core.locations (
    location_id        bigint primary key default nextval('core.seq_location'),
    location_key       varchar not null unique,        -- deterministic key, e.g. 'pt:35.011564,135.768149' or 'city-center:kyoto'
    -- v2 spot key (coordinates rounded to 6 decimals). Kept for reference only; in v3 the
    -- spot is the radius cluster in spot_id.
    spot_key           varchar not null,
    -- v3: the radius-cluster spot this location belongs to (core.spots). Null for
    -- approximate locations, which are not part of any spot, and until clustering runs.
    spot_id            bigint,
    spot_distance_m    double check (spot_distance_m >= 0),  -- distance to the spot's anchor
    spot_assigned_at   timestamptz,
    name               varchar,                        -- display name, may be null
    name_ja            varchar,
    city_id            varchar,
    district_id        varchar,
    latitude           double not null check (latitude between -90 and 90),
    longitude          double not null check (longitude between -180 and 180),
    geom               geometry,                     -- ST_Point(longitude, latitude); set whenever lat/lon are written
    -- How the coordinates were found (open point 3).
    coordinate_source  varchar not null check (coordinate_source in (
                           'unsplash_photo',        -- position from the photo's own detail response
                           'nominatim_place_name',  -- forward geocode of the Unsplash place name
                           'city_center_default',   -- no usable point: pinned at the city centre
                           'manual')),              -- set by hand, if ever
    -- How precise they are. Kept apart from the source, because a photo's own GPS
    -- can still be a shared city-centre point.
    coordinate_precision varchar not null check (coordinate_precision in (
                           'exact',                 -- specific spot
                           'shared_point',          -- identical point used by several photos
                           'area_centroid',         -- centre of a city, ward or other area
                           'city_center_default',   -- city-name-only photo placed at the city centre (inferred rule)
                           'unknown')),
    is_approximate     boolean not null default false, -- drives the hollow pin in the design
    shared_point_photos integer check (shared_point_photos >= 1),  -- photos using this exact point
    district_method    varchar check (district_method in ('point_in_polygon', 'manual')),
    city_check         varchar check (city_check in ('inside_city', 'inside_district', 'outside_city', 'no_boundary')),
    geocode_id         bigint,                         -- ops.geocode_cache row, when source is nominatim
    created_at         timestamptz not null default current_timestamp,
    updated_at         timestamptz not null default current_timestamp,
    check (not (latitude = 0 and longitude = 0)),
    check (coordinate_source <> 'nominatim_place_name' or geocode_id is not null),
    check (district_id is null or district_method is not null),
    -- An approximate precision must be marked approximate.
    check (coordinate_precision not in ('shared_point', 'area_centroid', 'city_center_default', 'unknown') or is_approximate),
    check (coordinate_source <> 'city_center_default' or coordinate_precision = 'city_center_default'),
    -- Approximate city-centre pins are not part of any spot.
    check (not is_approximate or spot_id is null),
    check (spot_id is null or spot_assigned_at is not null)
);

------------------------------------------------------------------------------
-- 2b. Spots: radius clusters of exact locations (v3)
------------------------------------------------------------------------------

-- One row per spot. A spot is created by the first exact location that is not within
-- the radius of an existing spot's anchor in the same city. The anchor is fixed at
-- creation and never moves, and a location's spot_id is never changed automatically.
-- That keeps spots stable across hourly runs: new photos can add locations to existing
-- spots or create new spots, but never reshuffle earlier assignments.
--
-- Method (leader clustering), run after each validation step, in a fixed order
-- (location first_seen, then location_id):
--   1. Take each exact location (is_approximate = false) with spot_id null.
--   2. Find spots in the same city whose anchor is within spot_radius_m
--      (ST_Distance_Sphere, metres). Join the nearest one; ties go to the lowest spot_id.
--   3. If there is none, create a new spot with this location as its anchor.
--
-- Chain effect: A near B and B near C, but A far from C. Because membership is
-- measured from the fixed anchor, not from any member, a chain does not merge into
-- one long spot. If A anchors a spot and B is within 50 m of A, B joins A. If C is
-- within 50 m of B but more than 50 m from A, C does not join A's spot; it joins
-- another spot within 50 m of its own anchor, or starts a new one.
-- Trade-off: the result depends slightly on the order locations are processed, which
-- is why the order is fixed and assignments are stored rather than recomputed.
create table if not exists core.spots (
    spot_id            bigint primary key default nextval('core.seq_spot'),
    city_id            varchar not null,
    anchor_location_id bigint not null,               -- the location that created the spot
    anchor_latitude    double not null check (anchor_latitude between -90 and 90),
    anchor_longitude   double not null check (anchor_longitude between -180 and 180),
    anchor_geom        geometry,                      -- ST_Point(anchor_longitude, anchor_latitude)
    radius_m           double not null check (radius_m > 0),  -- radius in force when the spot was created
    name               varchar,                       -- optional display name, e.g. from the most common place name
    created_run_id     bigint,
    created_at         timestamptz not null default current_timestamp,
    unique (anchor_location_id)
);
create index if not exists spots_anchor_rtree on core.spots using rtree (anchor_geom);
create index if not exists locations_geom_rtree on core.locations using rtree (geom);

------------------------------------------------------------------------------
-- 3. Photos
------------------------------------------------------------------------------

-- One row per Unsplash photo, ever seen. Never replaced wholesale: hourly runs upsert.
-- Decision on open point 1: location_id lives here; there is no photo_locations link table.
create table if not exists core.photos (
    photo_id              varchar primary key,
    description           varchar,
    alt_description       varchar,
    width                 integer check (width > 0),
    height                integer check (height > 0),
    color                 varchar,
    photographer_name     varchar,
    photographer_username varchar,
    photographer_url      varchar,                     -- attribution
    photo_url             varchar,                     -- attribution
    image_url_raw         varchar,
    image_url_full        varchar,
    image_url_regular     varchar,
    image_url_small       varchar,
    image_url_thumb       varchar,
    camera_make           varchar,
    camera_model          varchar,
    exposure_time         varchar,
    aperture              double,
    focal_length          double,
    iso                   integer,
    uploaded_at           timestamptz,                 -- Unsplash created_at

    -- Location exactly as Unsplash sent it (from the detail response).
    unsplash_location_name    varchar,
    unsplash_location_city    varchar,
    unsplash_location_country varchar,
    unsplash_latitude         double,
    unsplash_longitude        double,
    location_status           varchar check (location_status in (   -- current dbt filter result
                                  'coordinates_and_place_name', 'coordinates_only', 'place_name_only',
                                  'city_or_country_only', 'no_location')),

    -- Where the pin goes (open point 1).
    location_id           bigint,

    -- Outcome of validation.
    validation_status     varchar not null default 'pending' check (validation_status in (
                              'pending',        -- detail not looked up yet, or not validated yet
                              'usable',         -- passes every check and is eligible to render (may be approximate; may still be hidden by the spot cap or the city limit)
                              'rejected',       -- filtered out; see rejection_reason
                              'needs_review')), -- could not decide automatically
    rejection_reason      varchar check (rejection_reason in (
                              'no_location',            -- nothing at all
                              'country_only',           -- location only says Japan (any language)
                              'city_only',              -- no longer used for target cities: city-name-only photos are now
                                                        -- shown as approximate (inferred rule); kept for old rows
                              'wrong_city',             -- no longer used: a photo in another target city is filed there
                              'outside_target_cities',  -- coordinates outside Kyoto, Osaka and Tokyo, e.g. Fujiyoshida
                              'geocode_failed',         -- place name but Nominatim found nothing usable
                              'geocode_ambiguous',      -- several plausible matches
                              'photo_unavailable',      -- Unsplash returned 404
                              'sample_data')),          -- fictional SAMPLE rows
    validated_city_id     varchar,  -- v1 name; kept, superseded by assigned_city_id
    -- City assignment (Logan: coordinates are the main source of truth).
    assigned_city_id      varchar,  -- city the photo is filed under
    city_assignment_method varchar check (city_assignment_method in (
                              'coordinates_boundary',   -- point-in-polygon of the photo's own coordinates
                              'geocoded_boundary',      -- point-in-polygon of a Nominatim point for its place name
                              'city_name_only',         -- no point; city taken from the city name / search (inferred)
                              'manual')),
    validated_at          timestamptz,
    validation_version    integer,                     -- rule version, so a rule change can re-check rows

    detail_response_id    bigint,                      -- raw.api_responses row holding the detail JSON
    detail_status         varchar not null default 'pending' check (detail_status in (
                              'pending', 'saved', 'not_found', 'legacy_missing')),
    detail_attempts       integer not null default 0 check (detail_attempts >= 0),
    first_seen_run_id     bigint,
    first_seen_at         timestamptz not null default current_timestamp,
    last_seen_at          timestamptz not null default current_timestamp,
    updated_at            timestamptz not null default current_timestamp,

    check ((unsplash_latitude is null) = (unsplash_longitude is null)),
    check ((validation_status = 'rejected') = (rejection_reason is not null)),
    check (validation_status <> 'usable' or location_id is not null),
    check (validation_status <> 'usable' or assigned_city_id is not null),
    check (assigned_city_id is null or city_assignment_method is not null)
);
create index if not exists photos_location_id on core.photos (location_id);
create index if not exists photos_validation on core.photos (validation_status, assigned_city_id);

-- Which search found which photo: provenance only. A photo found by the Kyoto search
-- whose coordinates are in Osaka is filed under Osaka (assigned_city_id), while this
-- table still records that the Kyoto search found it. A photo can turn up in several
-- cities' searches or on several pages; this keeps that history without duplicating it.
create table if not exists core.photo_discoveries (
    photo_id        varchar not null,
    city_id         varchar not null,
    search_page     integer not null check (search_page > 0),
    result_position integer check (result_position > 0),
    first_run_id    bigint,
    first_seen_at   timestamptz not null default current_timestamp,
    primary key (photo_id, city_id, search_page)
);

------------------------------------------------------------------------------
-- 3b. Photo grades (for the grading system Logan wants later)
------------------------------------------------------------------------------

-- One row per scoring of a photo. History is kept, so a new scoring method or a
-- re-score never overwrites an earlier score. The scoring method is left open.
-- The pull job stores every photo; grading later decides which photos are preferred
-- when a spot is over its cap or when the target is raised.
create table if not exists core.photo_grades (
    grade_id        bigint primary key default nextval('core.seq_photo_grade'),
    photo_id        varchar not null,
    scoring_method  varchar not null,                  -- name of the method, e.g. 'manual_v1'; not decided yet
    scoring_version varchar,
    quality_score   double,                            -- null = not scored
    grade_label     varchar,                           -- optional, e.g. 'best', 'good'
    graded_by       varchar,                           -- 'logan', or a model/script name
    notes           varchar,
    graded_at       timestamptz not null default current_timestamp
);
create index if not exists photo_grades_photo on core.photo_grades (photo_id, graded_at);

-- Which scoring method (and optionally which version) the map ranks photos by.
-- One row only. Both values start null, meaning no grading yet, so every score is
-- ignored and photos rank by first seen. Changing the method is a deliberate update.
create table if not exists ops.render_settings (
    settings_id               integer primary key default 1 check (settings_id = 1),
    current_scoring_method    varchar,                 -- must match core.photo_grades.scoring_method
    current_scoring_version   varchar,                 -- null = any version of that method
    updated_at                timestamptz not null default current_timestamp,
    updated_by                varchar
);
insert into ops.render_settings (settings_id) select 1
where not exists (select 1 from ops.render_settings where settings_id = 1);

-- The grade the map uses for each photo: the latest grade from the current scoring
-- method (and current version, if one is set). Empty while no method is chosen.
create or replace view core.photo_active_grade as
select g.photo_id, g.scoring_method, g.scoring_version, g.quality_score, g.grade_label, g.graded_by, g.graded_at
from core.photo_grades g
join ops.render_settings r
  on r.settings_id = 1
 and r.current_scoring_method is not null
 and g.scoring_method = r.current_scoring_method
 and (r.current_scoring_version is null or g.scoring_version = r.current_scoring_version)
qualify row_number() over (partition by g.photo_id order by g.graded_at desc, g.grade_id desc) = 1;

-- The latest grade per photo and method (history lookup; not used for rendering).
create or replace view core.photo_current_grade as
select photo_id, scoring_method, scoring_version, quality_score, grade_label, graded_by, graded_at
from core.photo_grades
qualify row_number() over (partition by photo_id, scoring_method order by graded_at desc, grade_id desc) = 1;

------------------------------------------------------------------------------
-- 4. Raw API responses (append-only)
------------------------------------------------------------------------------

-- Every response body, unchanged. Lets us rebuild every derived table without
-- spending API requests again, and keeps hourly runs from overwriting history.
create table if not exists raw.api_responses (
    response_id   bigint primary key default nextval('raw.seq_api_response'),
    run_id        bigint,                              -- ops.pull_runs; null for imported older files
    service       varchar not null check (service in ('unsplash', 'nominatim', 'overpass')),
    endpoint      varchar not null check (endpoint in (
                      'search_photos', 'photo_detail', 'nominatim_search', 'nominatim_lookup', 'overpass_query')),
    request_params json,                               -- query, page, per_page, photo id; never the key
    city_id       varchar,
    photo_id      varchar,
    http_status   integer,
    body          json not null,
    body_sha256   varchar,
    source_file   varchar,                             -- file it was imported from, if any
    fetched_at    timestamptz not null default current_timestamp
);
create index if not exists api_responses_photo on raw.api_responses (photo_id);

------------------------------------------------------------------------------
-- 5. Scheduler state and request accounting
------------------------------------------------------------------------------

-- Progress per city. The scheduler works on the lowest pull_order city that is not done.
create table if not exists ops.city_pull_state (
    city_id            varchar primary key,
    state              varchar not null default 'waiting' check (state in (
                           'waiting', 'active', 'target_met', 'exhausted', 'paused')),
    next_search_page   integer not null default 1 check (next_search_page > 0),
    per_page           integer not null default 30 check (per_page between 1 and 30),
    search_total_pages integer,                        -- from the search response
    pages_fetched      integer not null default 0,
    photos_discovered  integer not null default 0,
    details_saved      integer not null default 0,
    usable_photos_stored integer not null default 0,   -- all usable photos filed under the city, including approximate
    counted_photos     integer not null default 0,     -- counted toward the target (see ops.city_progress); city done at target
    last_new_photo_at  timestamptz,
    updated_at         timestamptz not null default current_timestamp
);

-- One row per scheduled or manual run.
create table if not exists ops.pull_runs (
    run_id            bigint primary key default nextval('ops.seq_pull_run'),
    trigger           varchar not null check (trigger in ('schedule', 'manual', 'migration')),
    scheduler         varchar,                         -- Logan chose 'windows_task_scheduler' (hidden; logged in or not)
    started_at        timestamptz not null default current_timestamp,
    finished_at       timestamptz,
    status            varchar not null default 'running' check (status in (
                          'running', 'finished', 'stopped_rate_limit', 'stopped_error', 'skipped_locked', 'nothing_to_do')),
    city_id           varchar,
    request_budget    integer check (request_budget >= 0),
    unsplash_requests integer not null default 0,
    nominatim_requests integer not null default 0,
    search_pages      integer not null default 0,
    details_saved     integer not null default 0,
    new_photos        integer not null default 0,
    duplicate_photos  integer not null default 0,
    error_message     varchar,
    check (finished_at is null or finished_at >= started_at)
);

-- One row per HTTP request to Unsplash (and optionally Nominatim), written BEFORE
-- the request is sent, like today's data/request_log.json. The hourly limit is
-- counted from this table, so it survives across runs and schedulers.
create table if not exists ops.api_requests (
    request_id          bigint primary key default nextval('ops.seq_api_request'),
    run_id              bigint references ops.pull_runs (run_id),
    service             varchar not null check (service in ('unsplash', 'nominatim', 'overpass')),
    endpoint            varchar not null,
    photo_id            varchar,
    city_id             varchar,
    search_page         integer,
    requested_at        timestamptz not null default current_timestamp,
    http_status         integer,
    ratelimit_limit     integer,                       -- X-Ratelimit-Limit
    ratelimit_remaining integer,                       -- X-Ratelimit-Remaining
    outcome             varchar check (outcome in ('ok', 'not_found', 'rate_limited', 'http_error', 'network_error')),
    response_id         bigint
);
create index if not exists api_requests_time on ops.api_requests (service, requested_at);

-- Requests used in the rolling past 60 minutes, for the 50-per-hour check.
create or replace view ops.unsplash_requests_last_hour as
select count(*) as requests_last_hour,
       50 - count(*) as requests_left
from ops.api_requests
where service = 'unsplash'
  and (requested_at > current_timestamp - interval 1 hour
       or requested_at > current_timestamp);          -- future times count, as the file log does

------------------------------------------------------------------------------
-- 6. Nominatim cache
------------------------------------------------------------------------------

-- Every Nominatim answer is kept, including "nothing found", so the same query is
-- never sent twice. Also holds boundary lookups (polygon_geojson=1).
create table if not exists ops.geocode_cache (
    geocode_id       bigint primary key default nextval('ops.seq_geocode'),
    query_kind       varchar not null check (query_kind in ('place_name', 'city_boundary', 'district_boundary', 'reverse')),
    query_text       varchar not null,                 -- exactly as sent
    query_normalized varchar not null,                 -- trimmed, case/space-folded; the cache key
    params           json,
    found            boolean not null,
    result_count     integer,
    latitude         double check (latitude between -90 and 90),
    longitude        double check (longitude between -180 and 180),
    osm_type         varchar,
    osm_id           bigint,
    osm_class        varchar,                          -- e.g. 'amenity', 'boundary', 'place'
    osm_place_type   varchar,                          -- e.g. 'temple', 'administrative', 'city'
    display_name     varchar,
    bounding_box     double[],
    response         json not null,
    response_id      bigint,
    fetched_at       timestamptz not null default current_timestamp,
    unique (query_kind, query_normalized)
);

-- core.locations.geocode_id -> ops.geocode_cache.geocode_id crosses schemas, so it is a plain
-- column; a dbt relationship test checks it.

------------------------------------------------------------------------------
-- 7. Migration bookkeeping
------------------------------------------------------------------------------
create table if not exists ops.schema_migrations (
    migration_id  varchar primary key,                 -- e.g. '0002_hourly_schema'
    description   varchar not null,
    applied_at    timestamptz not null default current_timestamp,
    applied_by    varchar
);

------------------------------------------------------------------------------
-- 8. Seed rows for the three cities. Target 100 each, cap 10 per spot (Logan).
------------------------------------------------------------------------------
insert into core.cities (city_id, name_en, name_ja, search_query, pull_order) values
    ('kyoto', 'Kyoto', '京都市', 'Kyoto', 1),
    ('osaka', 'Osaka', '大阪市', 'Osaka', 2),
    ('tokyo', 'Tokyo', '東京都', 'Tokyo', 3)
on conflict (city_id) do nothing;

insert into ops.city_pull_state (city_id)
select city_id from core.cities
on conflict (city_id) do nothing;

------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------
-- 9. Counting and rendering rules (v3)
------------------------------------------------------------------------------

-- One row per usable photo, filed under the city its coordinates put it in.
--
-- Step 1, spot cap: exact photos are ranked within their spot (core.spots) by
--   quality score (once grading exists), then first seen, then photo_id.
--   The first max_photos_per_spot (10) are spot_selected. The rest are hidden
--   as 'over_spot_cap'. Approximate photos belong to no spot and skip this step.
-- Step 2, city limit: spot_selected exact photos AND all approximate photos are
--   ranked together within the city, by the same order. The first
--   target_usable_photos (100) are rendered. The rest are hidden as
--   'over_city_limit'.
--
-- Choice: approximate photos rank alongside exact ones for the city's 100,
-- because Logan said they count toward the count, with no rule giving either
-- kind priority. Until grading exists, "first seen" decides, so whichever photos
-- arrived first take the slots.
--
-- These flags are worked out by the view, not stored, so they follow re-checks,
-- new grades and setting changes. Nothing is deleted; hidden photos stay stored.
create or replace view core.photo_render_status as
with usable as (
    select
        p.photo_id,
        p.assigned_city_id as city_id,
        p.location_id,
        l.spot_id,
        l.is_approximate,
        l.coordinate_precision,
        p.first_seen_at,
        (select g.quality_score from core.photo_active_grade g where g.photo_id = p.photo_id) as quality_score
    from core.photos p
    join core.locations l on l.location_id = p.location_id
    where p.validation_status = 'usable'
      and p.assigned_city_id is not null
),
spot_ranked as (
    select
        u.*,
        case when not u.is_approximate then
            row_number() over (
                partition by u.city_id, u.spot_id
                order by u.quality_score desc nulls last, u.first_seen_at, u.photo_id)
        end as spot_rank
    from usable u
),
spot_step as (
    select
        r.*,
        c.max_photos_per_spot,
        c.target_usable_photos,
        (r.is_approximate or (r.spot_id is not null and r.spot_rank <= c.max_photos_per_spot)) as passes_spot_cap
    from spot_ranked r
    join core.cities c on c.city_id = r.city_id
),
city_ranked as (
    select
        s.*,
        case when s.passes_spot_cap then
            row_number() over (
                partition by s.city_id, s.passes_spot_cap
                order by s.quality_score desc nulls last, s.first_seen_at, s.photo_id)
        end as city_rank
    from spot_step s
)
select
    photo_id,
    city_id,
    location_id,
    spot_id,
    is_approximate,
    coordinate_precision,
    quality_score,
    spot_rank,
    city_rank,
    max_photos_per_spot,
    target_usable_photos,
    passes_spot_cap,
    coalesce(passes_spot_cap and city_rank <= target_usable_photos, false) as is_rendered,
    -- counts toward the city's 100: the same as rendered, since the map shows at most 100
    coalesce(passes_spot_cap and city_rank <= target_usable_photos, false) as counts_toward_target,
    case
        when not is_approximate and spot_id is null then 'awaiting_spot'
        when not passes_spot_cap then 'over_spot_cap'
        when city_rank > target_usable_photos then 'over_city_limit'
        else 'rendered'
    end as render_status
from city_ranked;

-- Kept for readers of v2: same idea, with the v3 meaning of counted.
create or replace view core.photo_target_status as
select * from core.photo_render_status;

------------------------------------------------------------------------------
-- 10. What the map reads (built by dbt in practice; shown here as the contract)
------------------------------------------------------------------------------

-- Only photos the map renders: at most 10 per spot, at most 100 per city.
create or replace view core.map_photos as
select
    p.photo_id,
    l.location_id,
    l.location_key,
    sp.spot_id,
    sp.anchor_latitude as spot_anchor_latitude,
    sp.anchor_longitude as spot_anchor_longitude,
    l.name            as location_name,
    l.latitude,
    l.longitude,
    l.is_approximate,
    case when l.is_approximate then 'Approximate location: the exact spot was not available' end
                      as approximate_note,            -- wording to be decided
    l.coordinate_source,
    l.coordinate_precision,
    c.city_id,
    c.name_en         as city_name,
    p.city_assignment_method,
    d.district_id,
    d.name_en         as district_name,
    t.spot_rank,
    t.city_rank,
    t.quality_score,
    p.description,
    p.alt_description,
    p.photographer_name,
    p.photographer_url,
    p.photo_url,
    p.image_url_small,
    p.image_url_thumb,
    p.color,
    p.width,
    p.height
from core.photos p
join core.locations l on l.location_id = p.location_id
join core.photo_render_status t on t.photo_id = p.photo_id
left join core.spots sp on sp.spot_id = l.spot_id
left join core.cities c on c.city_id = p.assigned_city_id
left join core.districts d on d.district_id = l.district_id
where p.validation_status = 'usable'
  and t.is_rendered;

-- Usable photos that are stored but not rendered, with the reason.
create or replace view core.hidden_photos as
select
    p.photo_id,
    p.assigned_city_id as city_id,
    l.location_id,
    l.spot_id,
    l.is_approximate,
    t.spot_rank,
    t.city_rank,
    t.quality_score,
    t.render_status   as hidden_reason               -- over_spot_cap, over_city_limit, awaiting_spot
from core.photos p
join core.locations l on l.location_id = p.location_id
join core.photo_render_status t on t.photo_id = p.photo_id
where p.validation_status = 'usable'
  and not t.is_rendered;

-- Every usable photo with its render flag, for reports and checks.
create or replace view core.photo_display as
select
    p.photo_id,
    t.city_id,
    t.spot_id,
    t.is_approximate,
    t.is_rendered,
    t.render_status
from core.photos p
join core.photo_render_status t on t.photo_id = p.photo_id;

-- Progress toward each city's target of 100 rendered photos.
create or replace view ops.city_progress as
select
    c.pull_order,
    c.city_id,
    c.target_usable_photos,
    c.max_photos_per_spot,
    c.spot_radius_m,
    s.state,
    s.next_search_page,
    count(t.photo_id) filter (where t.is_rendered)                              as rendered_photos,
    count(t.photo_id) filter (where t.is_rendered)                              as counted_photos,
    count(t.photo_id) filter (where t.is_rendered and t.is_approximate)         as rendered_approximate_photos,
    count(t.photo_id) filter (where t.is_rendered and not t.is_approximate)     as rendered_exact_photos,
    count(t.photo_id)                                                          as usable_photos_stored,
    count(t.photo_id) filter (where t.render_status = 'over_spot_cap')          as hidden_over_spot_cap,
    count(t.photo_id) filter (where t.render_status = 'over_city_limit')        as hidden_over_city_limit,
    count(t.photo_id) filter (where t.render_status = 'awaiting_spot')          as awaiting_spot,
    count(t.photo_id) filter (where t.is_rendered) >= c.target_usable_photos    as target_met,
    greatest(c.target_usable_photos - count(t.photo_id) filter (where t.is_rendered), 0) as counted_photos_needed
from core.cities c
join ops.city_pull_state s using (city_id)
left join core.photo_render_status t on t.city_id = c.city_id
group by c.pull_order, c.city_id, c.target_usable_photos, c.max_photos_per_spot, c.spot_radius_m, s.state, s.next_search_page;

-- Provenance: which searches found the photos filed under each city.
create or replace view ops.city_provenance as
select
    p.assigned_city_id as filed_under_city,
    d.city_id          as found_by_search_city,
    count(distinct p.photo_id) as photos
from core.photos p
join core.photo_discoveries d on d.photo_id = p.photo_id
where p.assigned_city_id is not null
group by all;
