-- Every saved price, one row per snapshot x event x book x market x outcome, with the ESPN game it
-- belongs to, which side the outcome is, its no-vig probability within that market, and whether it
-- is the opening or closing number for that book.
with l as (
    select o.*, m.game_key, m.home_outcome, m.away_outcome
    from {{ ref('stg_odds_lines') }} o
    left join {{ ref('int_odds_event_map') }} m using (event_id)
), sided as (
    select *,
        case when market = 'totals' then lower(outcome)
             when outcome = home_outcome then 'home'
             when outcome = away_outcome then 'away'
             when outcome = 'Draw' then 'draw' end                                       as side,
        {{ implied('price') }}                                                           as implied_prob,
        snapshot_utc < commence_utc                                                      as pregame
    from l
)
select
    md5(concat_ws('|', snapshot_utc, event_id, book, market, outcome))                    as snapshot_line_id,
    snapshot_utc, sport, event_id, game_key, commence_utc, home_team, away_team,
    book, market, outcome, side, point, price, book_last_update,
    implied_prob,
    implied_prob / sum(implied_prob) over (partition by snapshot_utc, event_id, book, market) as no_vig_prob,
    sum(implied_prob) over (partition by snapshot_utc, event_id, book, market) - 1           as overround,
    round(date_diff('minute', snapshot_utc, commence_utc) / 60.0, 1)                        as hours_to_start,
    pregame,
    pregame and snapshot_utc = min(case when pregame then snapshot_utc end)
        over (partition by event_id, book, market, outcome)                                   as is_opening,
    pregame and snapshot_utc = max(case when pregame then snapshot_utc end)
        over (partition by event_id, book, market, outcome)                                   as is_closing,
    source_file
from sided
