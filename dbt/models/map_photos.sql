-- What the map shows: rendered photos only, at most 10 per spot and 100 per city.
-- SAMPLE photos can never appear here, because they are rejected as sample_data.
select *
from {{ source('core', 'map_photos') }}
where not starts_with(upper(photo_id), 'SAMPLE')
