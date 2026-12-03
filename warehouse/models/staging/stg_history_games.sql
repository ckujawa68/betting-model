-- Historical games (data/history/<sport>.json), unpacked from column-wise lists into rows.
-- Team, league and season are stored as indexes into lookup lists; day is days since t0.
with files as (
    select sport, t0, teams, leagues, seasons, cols from {{ source('raw', 'history') }}
), rows as (
    select
        sport, t0, teams, leagues, seasons,
        unnest(cols.day) as day, unnest(cols.se) as se, unnest(cols.lg) as lg,
        unnest(cols.h) as h, unnest(cols.a) as a, unnest(cols.hs) as hs, unnest(cols."as") as as_,
        unnest(cols.neu) as neu, unnest(cols.po) as po, unnest(cols.spr) as spr, unnest(cols.sph) as sph,
        unnest(cols.spa) as spa, unnest(cols.tot) as tot, unnest(cols.op) as op, unnest(cols.up) as up,
        unnest(cols.mlh) as mlh, unnest(cols.mla) as mla, unnest(cols.mld) as mld,
        unnest(cols.rh) as rh, unnest(cols.ra) as ra
    from files
)
select
    sport,
    leagues[lg + 1]                         as league_name,
    seasons[se + 1]                         as season,
    cast(t0 + cast(day as integer) as date) as game_date,
    teams[h + 1]                            as home_team,
    teams[a + 1]                            as away_team,
    cast(hs as integer)                     as home_score,
    cast(as_ as integer)                    as away_score,
    neu = 1                                 as neutral,
    po = 1                                  as playoff,
    -- A few archive rows carry impossible lines (Utah -90.5 vs Mississippi Valley State, 2019): blank them, keep a flag.
    case when abs(spr) <= 60 then cast(spr as double) end as close_home_spread,
    abs(spr) > 60                           as line_suspect,
    cast(sph as integer)                    as close_home_spread_price,
    cast(spa as integer)                    as close_away_spread_price,
    cast(tot as double)                     as close_total,
    cast(op as integer)                     as close_over_price,
    cast(up as integer)                     as close_under_price,
    cast(mlh as integer)                    as close_home_ml,
    cast(mla as integer)                    as close_away_ml,
    cast(mld as integer)                    as close_draw_ml,
    cast(rh as integer)                     as home_rest_days,
    cast(ra as integer)                     as away_rest_days
from rows
