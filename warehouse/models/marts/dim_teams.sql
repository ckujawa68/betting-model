-- Every team name each source uses, per sport. Odds API names are linked to the ESPN name of the
-- same team through matched games, so the two feeds can be joined.
with espn as (
    select sport, team_name, min(start_utc)::date as first_seen, max(start_utc)::date as last_seen, count(*) as games
    from (select sport, home_team as team_name, start_utc from {{ ref('stg_results') }}
          union all select sport, away_team, start_utc from {{ ref('stg_results') }})
    group by all
), history as (
    select sport, team_name, min(game_date) as first_seen, max(game_date) as last_seen, count(*) as games
    from (select sport, home_team as team_name, game_date from {{ ref('stg_history_games') }}
          union all select sport, away_team, game_date from {{ ref('stg_history_games') }})
    group by all
), odds_link as (
    select sport, odds_name, mode(espn_name) as espn_name
    from (select sport, home_outcome as odds_name, case when swapped then espn_away_team else espn_home_team end as espn_name
          from {{ ref('int_odds_event_map') }} where matched
          union all
          select sport, away_outcome, case when swapped then espn_home_team else espn_away_team end
          from {{ ref('int_odds_event_map') }} where matched)
    group by all
), odds as (
    select sport, team_name, min(commence_utc)::date as first_seen, max(commence_utc)::date as last_seen,
           count(distinct event_id) as games
    from (select sport, home_team as team_name, commence_utc, event_id from {{ ref('stg_odds_lines') }}
          union all select sport, away_team, commence_utc, event_id from {{ ref('stg_odds_lines') }})
    group by all
)
select md5(concat_ws('|', 'espn', sport, team_name)) as team_key, 'espn' as source, sport, team_name,
       team_name as espn_name, first_seen, last_seen, games from espn
union all
select md5(concat_ws('|', 'history', sport, team_name)), 'history', sport, team_name,
       cast(null as varchar), first_seen, last_seen, games from history
union all
select md5(concat_ws('|', 'odds', o.sport, o.team_name)), 'odds', o.sport, o.team_name,
       k.espn_name, o.first_seen, o.last_seen, o.games
from odds o left join odds_link k on k.sport = o.sport and k.odds_name = o.team_name
