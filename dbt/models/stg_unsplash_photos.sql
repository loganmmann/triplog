with trimmed as (

    select
        * replace (
            nullif(trim(location_name), '') as location_name,
            nullif(trim(location_city), '') as location_city,
            nullif(trim(location_country), '') as location_country
        ),
        -- 0,0 is open ocean, so it means "no coordinates" for a Kyoto search.
        coalesce(
            latitude between -90 and 90
            and longitude between -180 and 180
            and not (latitude = 0 and longitude = 0),
            false
        ) as has_coordinates
    from {{ source('raw', 'unsplash_photos') }}

)

select
    * replace (
        case when has_coordinates then latitude end as latitude,
        case when has_coordinates then longitude end as longitude
    )
from trimmed
