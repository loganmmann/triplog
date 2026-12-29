select location_id from {{ source('core', 'locations') }} where is_approximate and spot_id is not null
