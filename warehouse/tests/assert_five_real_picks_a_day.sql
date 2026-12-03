{{ config(severity='warn') }}
-- Standing instruction since Dec 1, 2026: exactly 5 real picks a day.
select game_date, count(*) as picks from {{ ref('fct_picks') }}
where track = 'real' and game_date >= date '2026-12-01' and result <> 'nobet'
group by 1 having count(*) <> 5
