-- CLV on a spread is points gained from our side: pick line minus closing line
-- (+4.5 that closes +3.5 is +1; -2.5 that closes -3.5 is +1). A stored clv with the wrong sign fails here.
select pick_id, track, pick_line, close_line, clv
from {{ ref('fct_picks') }}
where bet_type = 'spread' and pick_line is not null and close_line is not null and clv is not null
  and abs(clv - (pick_line - close_line)) > 0.05
