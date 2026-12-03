-- Every pick from every track in one table: real, practice, scout and the model-only tracks.
-- Units are recomputed from result and odds here, so the record never depends on a stored number.
with human as (
    select
        pick_id, track, cast(null as varchar) as model, sport, league, game_date, pick_date, start_utc, game, pick,
        bet_type, side, line, odds, opp_odds, est_prob, prior_rate, open_line,
        coalesce(pick_line, line) as pick_line, line_pick_utc, close_line, clv, horizon, hours_to_start,
        top3, number1, result, final_score, margin, loss_reason, factors,
        situation_role, situation_band, situation_venue, situation_timing,
        cbb_model_edge as model_edge, game_key, odds_event_id, why
    from {{ ref('stg_picks') }}
), model as (
    select
        pick_id, 'model' as track, model, sport, sport as league, game_date, pick_date, start_utc, game, pick,
        bet_type, side, line, odds, opp_odds, est_prob, cast(null as double) as prior_rate, open_line,
        line as pick_line, line_pick_utc, close_line, clv, horizon, hours_to_start,
        false as top3, false as number1, result, final_score, margin, cast(null as varchar) as loss_reason,
        cast(null as varchar[]) as factors,
        case when coalesce(line, -odds) < 0 then 'favorite' when coalesce(line, -odds) > 0 then 'underdog' else 'pickem' end as situation_role,
        cast(null as varchar) as situation_band, side as situation_venue, cast(null as varchar) as situation_timing,
        edge as model_edge, sport || '|' || espn_id as game_key, odds_event_id, why
    from {{ ref('stg_model_picks') }}
)
select
    *,
    {{ units('result', 'odds') }}                       as units,
    {{ implied('odds') }}                               as breakeven_prob,
    est_prob - {{ implied('odds') }}                    as est_edge,
    result in ('win', 'loss', 'push')                   as is_graded,
    case when line_pick_utc is not null and start_utc is not null
         then round(date_diff('minute', line_pick_utc, start_utc) / 60.0, 1) end as hours_before_start
from (select * from human union all select * from model)
