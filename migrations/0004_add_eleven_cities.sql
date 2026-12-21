-- TripLog: add Nagoya, Hiroshima, Nagasaki, Naha, Yokohama, Kobe, Kanazawa, Sendai, Sapporo,
-- Fukuoka and Nara. Inserts new rows only; Kyoto, Osaka and Tokyo and their pull state are not touched.
-- Numbered 0004 because 0003 is the photo tags migration.
--
-- The new cities start paused, so the hourly pull does not search them until they are unpaused.
-- pull_order 4 to 14 follows the order of the approved list and is a proposal.
-- Target 100, cap 10 per spot and 50 m spot radius come from the column defaults, as for the first three cities.
-- Boundaries, centres and OSM ids stay empty until the boundary loader runs.

insert into core.cities (city_id, name_en, name_ja, search_query, pull_order) values
    ('nagoya',    'Nagoya',    '名古屋市', 'Nagoya',    4),
    ('hiroshima', 'Hiroshima', '広島市',   'Hiroshima', 5),
    ('nagasaki',  'Nagasaki',  '長崎市',   'Nagasaki',  6),
    ('naha',      'Naha',      '那覇市',   'Naha',      7),
    ('yokohama',  'Yokohama',  '横浜市',   'Yokohama',  8),
    ('kobe',      'Kobe',      '神戸市',   'Kobe',      9),
    ('kanazawa',  'Kanazawa',  '金沢市',   'Kanazawa',  10),
    ('sendai',    'Sendai',    '仙台市',   'Sendai',    11),
    ('sapporo',   'Sapporo',   '札幌市',   'Sapporo',   12),
    ('fukuoka',   'Fukuoka',   '福岡市',   'Fukuoka',   13),
    ('nara',      'Nara',      '奈良市',   'Nara',      14)
on conflict (city_id) do nothing;

insert into ops.city_pull_state (city_id, state)
select city_id, 'paused' from core.cities
where city_id in ('nagoya', 'hiroshima', 'nagasaki', 'naha', 'yokohama', 'kobe',
                  'kanazawa', 'sendai', 'sapporo', 'fukuoka', 'nara')
on conflict (city_id) do nothing;
