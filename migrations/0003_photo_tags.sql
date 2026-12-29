-- TripLog photo tags: time of day and subject tags derived from saved Unsplash detail responses.

create table if not exists core.photo_tags (
    photo_id                 varchar primary key,   -- core.photos.photo_id (plain column, checked by dbt)
    time_of_day              varchar not null check (time_of_day in ('daylight', 'golden_hour', 'night')),
    time_of_day_is_default   boolean not null,      -- true when no time word matched and daylight was assumed
    is_temples_shrines       boolean not null,
    is_streets               boolean not null,
    is_nature_blossoms       boolean not null,
    is_architecture          boolean not null,
    is_people                boolean not null,
    is_food                  boolean not null,
    rules_version            varchar not null,      -- e.g. 'tags_v1'
    source_response_id       bigint not null,       -- raw.api_responses row that was read
    input_sha256             varchar not null,      -- hash of the prepared tags, description and alt text
    tagged_at                timestamptz not null default current_timestamp,
    check (not time_of_day_is_default or time_of_day = 'daylight')
);

-- Which words matched, and in which source. Lets anyone see why a photo got a tag.
create table if not exists core.photo_tag_matches (
    photo_id     varchar not null,
    tag          varchar not null check (tag in ('night', 'golden_hour', 'temples_shrines', 'streets', 'nature_blossoms', 'architecture', 'people', 'food')),
    source_field varchar not null check (source_field in ('tags', 'description', 'alt_description')),
    keyword      varchar not null,
    primary key (photo_id, tag, source_field, keyword)
);

-- The keyword lists and rules version in force. One row per rule set.
create table if not exists ops.tag_rules (
    rules_version  varchar primary key,
    rules_sha256   varchar not null,    -- hash of the keyword lists and decision order
    description    varchar,
    created_at     timestamptz not null default current_timestamp
);

-- The map views, unchanged, with the tag columns added at the end.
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
                      as approximate_note,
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
    p.height,
    tg.time_of_day,
    coalesce(tg.is_temples_shrines, false) as is_temples_shrines,
    coalesce(tg.is_streets, false)         as is_streets,
    coalesce(tg.is_nature_blossoms, false) as is_nature_blossoms,
    coalesce(tg.is_architecture, false)    as is_architecture,
    coalesce(tg.is_people, false)          as is_people,
    coalesce(tg.is_food, false)            as is_food,
    tg.rules_version                       as tag_rules_version
from core.photos p
join core.locations l on l.location_id = p.location_id
join core.photo_render_status t on t.photo_id = p.photo_id
left join core.spots sp on sp.spot_id = l.spot_id
left join core.cities c on c.city_id = p.assigned_city_id
left join core.districts d on d.district_id = l.district_id
left join core.photo_tags tg on tg.photo_id = p.photo_id
where p.validation_status = 'usable'
  and t.is_rendered;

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
    t.render_status   as hidden_reason,               -- over_spot_cap, over_city_limit, awaiting_spot
    tg.time_of_day,
    coalesce(tg.is_temples_shrines, false) as is_temples_shrines,
    coalesce(tg.is_streets, false)         as is_streets,
    coalesce(tg.is_nature_blossoms, false) as is_nature_blossoms,
    coalesce(tg.is_architecture, false)    as is_architecture,
    coalesce(tg.is_people, false)          as is_people,
    coalesce(tg.is_food, false)            as is_food,
    tg.rules_version                       as tag_rules_version
from core.photos p
join core.locations l on l.location_id = p.location_id
join core.photo_render_status t on t.photo_id = p.photo_id
left join core.photo_tags tg on tg.photo_id = p.photo_id
where p.validation_status = 'usable'
  and not t.is_rendered;
