with name_parts as (

    select
        *,
        string_split(strip_accents(lower(location_name)), ',') as location_name_parts,
        string_split(
            strip_accents(lower(concat_ws(
                ',', location_city, location_country, '{{ var("broad_place_names") | join(",") }}'
            ))),
            ','
        ) as broad_parts
    from {{ ref('stg_unsplash_photos') }}

),

specificity as (

    select
        * exclude (location_name_parts, broad_parts),
        coalesce(
            len(list_filter(
                list_transform(location_name_parts, lambda part: trim(part)),
                lambda part: part != ''
                    and not list_contains(list_transform(broad_parts, lambda broad: trim(broad)), part)
            )) > 0,
            false
        ) as has_specific_place_name
    from name_parts

)

select
    *,
    has_coordinates or has_specific_place_name as has_real_location,
    case
        when has_coordinates and has_specific_place_name then 'coordinates_and_place_name'
        when has_coordinates then 'coordinates_only'
        when has_specific_place_name then 'place_name_only'
        when coalesce(location_name, location_city, location_country) is not null
            then 'city_or_country_only'
        else 'no_location'
    end as location_status
from specificity
