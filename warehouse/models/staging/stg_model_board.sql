-- Every game on each morning's college basketball board, one row per board file and game.
with boards as (
    select json as b, regexp_extract(filename, '([0-9-]+)\.json$', 1) as board_date
    from {{ source('raw', 'model_board') }}
), games as (
    select board_date, unnest(from_json(b->'games', '["json"]')) as g from boards
)
select
    try_cast(board_date as date)                  as board_date,
    try_cast(g->>'espnId' as bigint)              as espn_id,
    g->>'oddsEventId'                             as odds_event_id,
    try_cast(g->>'date' as date)                  as game_date,
    g->>'game'                                    as game,
    try_cast(g->>'neutral' as boolean)            as neutral,
    try_cast(g->>'postedHomeSpread' as double)    as posted_home_spread,
    g->>'homeOddsName'                            as home_odds_name,
    try_cast(g->>'fairHomeSpread' as double)      as fair_home_spread,
    try_cast(g->>'edge' as double)                as raw_edge,
    try_cast(g->>'prob' as double)                as raw_prob,
    try_cast(g->>'blendFairHomeSpread' as double) as blend_fair_home_spread,
    try_cast(g->>'blendEdge' as double)           as blend_edge,
    try_cast(g->>'blendProb' as double)           as blend_prob,
    g->>'book'                                    as book,
    {{ parse_ts("g->>'snapshotUtc'") }}           as snapshot_utc
from games
