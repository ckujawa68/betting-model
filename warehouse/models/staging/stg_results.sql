-- Final scores from ESPN. A game can appear in two daily files; keep the most complete row.
with typed as (
    select
        league,
        espn_id,
        cast(start_utc as timestamptz)              as start_utc,
        state,
        status,
        completed = 'True'                          as completed,
        neutral = 'True'                            as neutral,
        home                                        as home_team,
        away                                        as away_team,
        try_cast(nullif(home_score, '') as integer) as home_score,
        try_cast(nullif(away_score, '') as integer) as away_score,
        try_cast(nullif(espn_spread, '') as double) as espn_home_spread,
        try_cast(nullif(espn_total, '') as double)  as espn_total,
        regexp_extract(filename, '[^/]+$')          as source_file
    from {{ source('raw', 'results') }}
)
select
    *,
    case when league in ('epl', 'laliga', 'seriea', 'bundesliga', 'ligue1', 'ucl', 'uel') then 'soccer' else league end as sport
from typed
qualify row_number() over (partition by league, espn_id order by completed desc, source_file desc) = 1
