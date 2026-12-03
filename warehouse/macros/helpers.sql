{# Timestamps in the pick files come in two shapes:
   '2026-11-25T19:00[America/Chicago]' (Central wall-clock time) and ISO with an offset ('2026-12-03T18:02+00:00').
   Returns a timestamptz (UTC session). #}
{% macro parse_ts(col) -%}
case
  when {{ col }} like '%[America/Chicago]' then timezone('America/Chicago', try_strptime(substr({{ col }}, 1, 16), '%Y-%m-%dT%H:%M'))
  when {{ col }} like '%[%' then try_cast(regexp_replace({{ col }}, '\[.*\]$', '') as timestamptz)
  else try_cast(replace({{ col }}, 'Z', '+00:00') as timestamptz)
end
{%- endmacro %}

{# Profit per 1 unit risked at American odds, for a graded result. #}
{% macro units(result, odds) -%}
case
  when {{ result }} = 'win' then case when {{ odds }} < 0 then 100.0 / -{{ odds }} else {{ odds }} / 100.0 end
  when {{ result }} = 'loss' then -1.0
  when {{ result }} in ('push', 'void') then 0.0
end
{%- endmacro %}

{# Break-even probability of American odds. #}
{% macro implied(odds) -%}
case when {{ odds }} < 0 then -{{ odds }} / (-{{ odds }} + 100.0) else 100.0 / ({{ odds }} + 100.0) end
{%- endmacro %}

{# Odds API sport key -> our sport code. #}
{% macro sport_from_odds_key(col) -%}
case {{ col }} when 'basketball_ncaab' then 'cbb' when 'basketball_nba' then 'nba' when 'icehockey_nhl' then 'nhl'
  when 'americanfootball_nfl' then 'nfl' when 'americanfootball_ncaaf' then 'cfb' else {{ col }} end
{%- endmacro %}

{# Free-text league names in the pick files -> one league code per competition. #}
{% macro league_code(sport, league) -%}
case
  when {{ sport }} = 'soccer' then case
      when {{ league }} ilike '%premier%' then 'epl' when {{ league }} ilike '%liga%' then 'laliga'
      when {{ league }} ilike '%serie a%' then 'seriea' when {{ league }} ilike '%bundesliga%' then 'bundesliga'
      when {{ league }} ilike '%ligue 1%' then 'ligue1' when {{ league }} ilike '%champions%' then 'ucl'
      when {{ league }} ilike '%europa%' then 'uel' else 'soccer-other' end
  else {{ sport }}
end
{%- endmacro %}
