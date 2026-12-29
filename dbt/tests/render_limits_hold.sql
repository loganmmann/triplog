-- At most 10 rendered photos per spot and at most the target (100) per city.
select 'spot' as scope, cast(spot_id as varchar) as id, count(*) as n
from {{ ref('map_photos') }}
where spot_id is not null
group by spot_id
having count(*) > 10
union all
select 'city', m.city_id, count(*)
from {{ ref('map_photos') }} m
join {{ source('core', 'cities') }} c on c.city_id = m.city_id
group by m.city_id, c.target_usable_photos
having count(*) > c.target_usable_photos
