-- Hourly ESPN lines: one row per game per distinct line, with when it was first seen and last confirmed.
select
    cast(first_seen_utc as timestamptz)              as first_seen_utc,
    cast(last_seen_utc as timestamptz)               as last_seen_utc,
    league,
    league || '|' || espn_id                         as game_key,
    espn_id,
    cast(start_utc as timestamptz)                   as start_utc,
    home                                             as home_team,
    away                                             as away_team,
    provider,
    try_cast(nullif(home_spread, '') as double)       as home_spread,
    try_cast(nullif(home_spread_price, '') as integer) as home_spread_price,
    try_cast(nullif(away_spread_price, '') as integer) as away_spread_price,
    try_cast(nullif(total, '') as double)             as total,
    try_cast(nullif(over_price, '') as integer)       as over_price,
    try_cast(nullif(under_price, '') as integer)      as under_price,
    try_cast(nullif(home_ml, '') as integer)          as home_ml,
    try_cast(nullif(away_ml, '') as integer)          as away_ml,
    try_cast(nullif(draw_ml, '') as integer)          as draw_ml,
    regexp_extract(filename, '[^/]+$')                as source_file
from {{ source('raw', 'espn_lines') }}
where first_seen_utc is not null and first_seen_utc <> ''
