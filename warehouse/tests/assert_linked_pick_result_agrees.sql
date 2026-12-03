-- For linked spread picks, the stored cover margin (score margin + line, from our side) must fit the ESPN
-- final, and the grade must fit the cover margin. A miss means a wrong link or a grading slip.
with p as (
    select p.*, g.home_margin
    from {{ ref('fct_picks') }} p join {{ ref('fct_games') }} g using (game_key)
    where p.track in ('real', 'practice') and p.bet_type = 'spread' and p.is_graded and g.completed
      and p.margin is not null and p.line is not null
)
select pick_id, pick, line, result, margin, home_margin
from p
where abs(abs(margin - line) - abs(home_margin)) > 0.01
   or (result = 'win' and margin <= 0) or (result = 'loss' and margin >= 0) or (result = 'push' and margin <> 0)
