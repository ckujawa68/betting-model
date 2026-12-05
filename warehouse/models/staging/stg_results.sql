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
-- league -> sport from the seed (engine/results.py SPORT_OF; a test keeps them in step)
select
    typed.*,
    coalesce(ls.sport, typed.league) as sport
from typed
left join {{ ref('league_sports') }} ls on ls.league = typed.league
qualify row_number() over (partition by typed.league, typed.espn_id order by typed.completed desc, typed.source_file desc) = 1
