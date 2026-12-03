{# Generic test: at most `n` rows share the same value of the column (e.g. one #1 pick per day). #}
{% test at_most_n_per(model, column_name, n=1) %}
select {{ column_name }}, count(*) as rows from {{ model }} group by 1 having count(*) > {{ n }}
{% endtest %}
