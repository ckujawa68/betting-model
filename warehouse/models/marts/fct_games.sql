-- One row per game, historical and live, with the score and the market's numbers.
-- History (data/history): closing lines from public archives, 2006 onward.
-- Live (data/results + odds snapshots): ESPN finals, opening and closing lines from our snapshots.
with history as (
    select
        md5(concat_ws('|', sport, game_date, home_team, away_team))  as game_key,
        'history'                                                    as source,
        sport, {{ league_code('sport', 'league_name') }}             as league, season,
        game_date, cast(null as timestamptz) as start_utc, cast(null as varchar) as espn_id,
        home_team, away_team, neutral, playoff, true as completed, 'STATUS_FINAL' as status,
        home_score, away_score,
        cast(null as double) as open_home_spread, close_home_spread,
        cast(null as double) as open_total, close_total, close_home_ml, close_away_ml, close_draw_ml,
        'history' as close_source, cast(null as integer) as close_minutes_before_start, cast(null as timestamptz) as first_seen_utc,
        home_rest_days, away_rest_days
    from {{ ref('stg_history_games') }} h
    -- a day the live feed covers comes from the live feed only (history files can run past the live start, e.g. NHL 2025-26)
    where not exists (
        select 1 from {{ ref('stg_results') }} r
        where r.sport = h.sport and cast(timezone('America/Chicago', r.start_utc) as date) = h.game_date
    )
    qualify row_number() over (partition by sport, game_date, home_team, away_team order by close_home_spread nulls last) = 1
), live as (
    select
        r.league || '|' || r.espn_id                                  as game_key,
        'live'                                                        as source,
        r.sport, r.league,
        case when r.sport in ('nfl', 'cfb') then cast(year(r.start_utc - interval 3 month) as varchar)
             else cast(year(r.start_utc - interval 6 month) as varchar) || '-' ||
                  right(cast(year(r.start_utc - interval 6 month) + 1 as varchar), 2) end as season,
        cast(timezone('America/Chicago', r.start_utc) as date)        as game_date,
        r.start_utc, r.espn_id, r.home_team, r.away_team, r.neutral, cast(null as boolean) as playoff,
        r.completed, r.status, r.home_score, r.away_score,
        -- game_lines (hourly ESPN + paid snapshots) first, then our snapshots alone, then ESPN's final odds field
        coalesce(gl.open_home_spread, l.open_home_spread)                         as open_home_spread,
        coalesce(gl.close_home_spread, l.close_home_spread, r.espn_home_spread)   as close_home_spread,
        coalesce(gl.open_total, l.open_total)                                     as open_total,
        coalesce(gl.close_total, l.close_total, r.espn_total)                     as close_total,
        coalesce(gl.close_home_ml, l.close_home_ml)                               as close_home_ml,
        coalesce(gl.close_away_ml, l.close_away_ml)                               as close_away_ml,
        gl.close_draw_ml,
        case when gl.close_home_spread is not null then gl.spread_close_source
             when l.close_home_spread is not null then 'paid'
             when r.espn_home_spread is not null then 'espn-final' end            as close_source,
        gl.close_minutes_before_start,
        gl.first_seen_utc,
        cast(null as integer) as home_rest_days, cast(null as integer) as away_rest_days
    from {{ ref('stg_results') }} r
    left join {{ ref('int_live_lines') }} l on l.game_key = r.league || '|' || r.espn_id
    left join {{ ref('stg_game_lines') }} gl on gl.game_key = r.league || '|' || r.espn_id
), unioned as (
    select * from history union all select * from live
)
select
    *,
    home_score - away_score                                        as home_margin,
    home_score + away_score                                        as total_points,
    case when completed and close_home_spread is not null then
        case sign(home_score - away_score + close_home_spread) when 1 then 'home' when -1 then 'away' else 'push' end
    end                                                            as spread_cover,
    case when completed and close_total is not null then
        case sign(home_score + away_score - close_total) when 1 then 'over' when -1 then 'under' else 'push' end
    end                                                            as total_result
from unioned
