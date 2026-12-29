-- SAMPLE photos must never be usable, rendered, or filed under a city.
select photo_id
from {{ ref('core_photos') }}
where is_sample
  and (validation_status = 'usable' or assigned_city_id is not null or location_id is not null)
union all
select photo_id from {{ ref('map_photos') }} where starts_with(upper(photo_id), 'SAMPLE')
