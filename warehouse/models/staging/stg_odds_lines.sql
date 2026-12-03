-- One row per snapshot x event x book x market x outcome, typed.
select
    cast(snapshot_utc as timestamptz)                     as snapshot_utc,
    {{ sport_from_odds_key('sport') }}                    as sport,
    sport                                                 as odds_sport_key,
    event_id,
    cast(commence_utc as timestamptz)                     as commence_utc,
    home                                                  as home_team,
    away                                                  as away_team,
    book,
    market,
    outcome,
    try_cast(nullif(nullif(point, ''), 'None') as double) as point,
    try_cast(price as double)::integer                    as price,
    try_cast(nullif(book_last_update, '') as timestamptz) as book_last_update,
    regexp_extract(filename, '[^/]+$')                    as source_file
from {{ source('raw', 'odds_lines') }}
