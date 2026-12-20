select * exclude (has_real_location)
from {{ ref('photos_classified') }}
where has_real_location
