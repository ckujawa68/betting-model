-- Opening and closing line per game, chosen across the hourly ESPN check and the paid snapshots.
select
    game_key, league, espn_id,
    cast(start_utc as timestamptz)                          as start_utc,
    home as home_team, away as away_team,
    cast(nullif(first_seen_utc, '') as timestamptz)         as first_seen_utc,
    nullif(first_seen_source, '')                           as first_seen_source,
    try_cast(nullif(open_home_spread, '') as double)        as open_home_spread,
    try_cast(nullif(open_total, '') as double)              as open_total,
    try_cast(nullif(open_home_ml, '') as integer)           as open_home_ml,
    try_cast(nullif(open_away_ml, '') as integer)           as open_away_ml,
    nullif(spread_close_source, '')                         as spread_close_source,
    cast(nullif(spread_close_utc, '') as timestamptz)       as spread_close_utc,
    try_cast(nullif(close_home_spread, '') as double)       as close_home_spread,
    try_cast(nullif(close_home_spread_price, '') as integer) as close_home_spread_price,
    try_cast(nullif(close_away_spread_price, '') as integer) as close_away_spread_price,
    nullif(total_close_source, '')                          as total_close_source,
    cast(nullif(total_close_utc, '') as timestamptz)        as total_close_utc,
    try_cast(nullif(close_total, '') as double)             as close_total,
    try_cast(nullif(close_over_price, '') as integer)       as close_over_price,
    try_cast(nullif(close_under_price, '') as integer)      as close_under_price,
    nullif(ml_close_source, '')                             as ml_close_source,
    try_cast(nullif(close_home_ml, '') as integer)          as close_home_ml,
    try_cast(nullif(close_away_ml, '') as integer)          as close_away_ml,
    try_cast(nullif(close_draw_ml, '') as integer)          as close_draw_ml,
    try_cast(nullif(minutes_before_start, '') as integer)   as close_minutes_before_start
from {{ source('raw', 'game_lines') }}
where game_key is not null and game_key <> ''
