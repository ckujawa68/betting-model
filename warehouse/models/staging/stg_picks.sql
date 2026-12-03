-- Real, practice and scout picks in one shape. Read as raw JSON objects so a field changing type
-- (a postmortem that is sometimes text, sometimes an object) can never break the load.
with raw as (
    select json as j, 'real' as file_track from {{ source('raw', 'real_picks') }}
    union all
    select json as j, 'practice' as file_track from {{ source('raw', 'practice_picks') }}
)
select
    j->>'id'                                                     as pick_id,
    case when file_track = 'real' then 'real'
         when j->>'src' = 'scout' then 'scout' else 'practice' end as track,
    j->>'sport'                                                  as sport,
    {{ league_code("j->>'sport'", "j->>'league'") }}             as league,
    j->>'league'                                                 as league_name,
    try_cast(j->>'date' as date)                                 as game_date,
    try_cast(j->>'pickDate' as date)                             as pick_date,
    {{ parse_ts("j->>'start'") }}                                as start_utc,
    j->>'game'                                                   as game,
    j->>'pick'                                                   as pick,
    j->>'betType'                                                as bet_type,
    j->>'side'                                                   as side,
    try_cast(j->>'line' as double)                               as line,
    try_cast(j->>'odds' as double)::integer                      as odds,
    try_cast(j->>'oppOdds' as double)::integer                   as opp_odds,
    try_cast(j->>'estCover' as double)                           as est_prob,
    try_cast(j->>'priorRate' as double)                          as prior_rate,
    try_cast(j->>'blendedRate' as double)                        as blended_rate,
    try_cast(j->>'openLine' as double)                           as open_line,
    try_cast(j->>'linePick' as double)                           as pick_line,
    {{ parse_ts("j->>'linePickTime'") }}                         as line_pick_utc,
    try_cast(j->>'closeLine' as double)                          as close_line,
    try_cast(j->>'clv' as double)                                as clv,
    j->>'horizon'                                                as horizon,
    try_cast(j->>'hoursToStart' as double)                       as hours_to_start,
    coalesce(try_cast(j->>'top3' as boolean), false)             as top3,
    coalesce(try_cast(j->>'number1' as boolean), false)          as number1,
    j->>'result'                                                 as result,
    j->>'final'                                                  as final_score,
    try_cast(j->>'margin' as double)                             as margin,
    nullif(j->>'lossReason', '')                                 as loss_reason,
    try_cast(j->'factors' as varchar[])                          as factors,
    j->'situation'->>'role'                                      as situation_role,
    j->'situation'->>'band'                                      as situation_band,
    j->'situation'->>'venue'                                     as situation_venue,
    j->'situation'->>'timing'                                    as situation_timing,
    try_cast(j->>'modelEdge' as double)                          as cbb_model_edge,
    j->>'gameKey'                                                as game_key,
    j->>'espnId'                                                 as espn_id,
    j->>'oddsEventId'                                            as odds_event_id,
    j->>'why'                                                    as why,
    j                                                            as raw_json
from raw
