-- No-vig probabilities within one market at one snapshot must add up to 1.
select snapshot_utc, event_id, book, market, sum(no_vig_prob) as total
from {{ ref('fct_odds_snapshots') }}
group by all
having abs(sum(no_vig_prob) - 1) > 1e-6
