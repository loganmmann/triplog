-- One row per photo ever seen, with its validation result and location.
-- SAMPLE photos are flagged so reports can leave them out.
select
    p.photo_id,
    starts_with(upper(p.photo_id), 'SAMPLE') or p.rejection_reason = 'sample_data' as is_sample,
    p.detail_status,
    p.validation_status,
    p.rejection_reason,
    p.assigned_city_id,
    p.city_assignment_method,
    p.location_id,
    l.location_key,
    l.spot_id,
    l.is_approximate,
    l.coordinate_source,
    l.coordinate_precision,
    p.location_status,
    p.unsplash_location_name,
    p.description,
    p.alt_description,
    p.first_seen_at
from {{ source('core', 'photos') }} p
left join {{ source('core', 'locations') }} l on l.location_id = p.location_id
