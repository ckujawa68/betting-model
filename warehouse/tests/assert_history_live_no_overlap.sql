{{ config(severity='warn') }}
-- A day should come from history or from the live feed, not both, or games would be counted twice.
select h.sport, h.game_date
from (select distinct sport, game_date from {{ ref('fct_games') }} where source = 'history') h
join (select distinct sport, game_date from {{ ref('fct_games') }} where source = 'live') l using (sport, game_date)
