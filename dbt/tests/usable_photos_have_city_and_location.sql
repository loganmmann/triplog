select photo_id from {{ source('core', 'photos') }}
where validation_status = 'usable' and (assigned_city_id is null or location_id is null)
