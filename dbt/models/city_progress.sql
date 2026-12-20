-- Progress toward 100 rendered photos per city, in pull order.
select * from {{ source('ops', 'city_progress') }}
