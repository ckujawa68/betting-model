-- A pick linked to a game must be about that game: its date within a day, and same sport.
select p.pick_id, p.game, p.game_date, g.game_date as linked_date, g.home_team, g.away_team
from {{ ref('fct_picks') }} p
join {{ ref('fct_games') }} g using (game_key)
where p.track <> 'model' and (abs(date_diff('day', p.game_date, g.game_date)) > 1 or p.sport <> g.sport)
