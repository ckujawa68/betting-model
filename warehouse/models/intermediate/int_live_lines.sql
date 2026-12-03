-- Opening and closing numbers per ESPN game from our own snapshots: DraftKings first, then FanDuel.
with s as (
    select * from {{ ref('fct_odds_snapshots') }} where game_key is not null and pregame
), picked as (
    select game_key, market, side, point, price, is_opening, is_closing, book,
           row_number() over (partition by game_key, market, side, is_opening, is_closing
                              order by case book when 'draftkings' then 0 when 'fanduel' then 1 else 2 end) as rk
    from s where is_opening or is_closing
)
select
    game_key,
    max(case when is_opening and market = 'spreads' and side = 'home' then point end) as open_home_spread,
    max(case when is_closing and market = 'spreads' and side = 'home' then point end) as close_home_spread,
    max(case when is_opening and market = 'totals' and side = 'over' then point end)  as open_total,
    max(case when is_closing and market = 'totals' and side = 'over' then point end)  as close_total,
    max(case when is_closing and market = 'h2h' and side = 'home' then price end)     as close_home_ml,
    max(case when is_closing and market = 'h2h' and side = 'away' then price end)     as close_away_ml,
    max(case when is_closing and market = 'spreads' and side = 'home' then book end)  as close_book
from picked where rk = 1
group by 1
