-- Every stored API response, append-only, with the body kept as JSON.
select
    response_id,
    run_id,
    service,
    endpoint,
    city_id,
    photo_id,
    http_status,
    source_file,
    fetched_at,
    starts_with(upper(coalesce(photo_id, '')), 'SAMPLE') as is_sample
from {{ source('raw_responses', 'api_responses') }}
