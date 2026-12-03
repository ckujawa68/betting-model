{{ config(severity='warn') }}
-- A graded pick should say what the final score was.
select pick_id, track, result from {{ ref('fct_picks') }}
where result in ('win', 'loss', 'push') and (final_score is null or final_score = '')
