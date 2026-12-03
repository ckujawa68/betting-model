{# Generic test: the combination of columns is unique (no dbt_utils dependency). #}
{% test dbt_utils_free_unique_combination(model, columns) %}
select {{ columns | join(', ') }}, count(*) as rows from {{ model }} group by all having count(*) > 1
{% endtest %}
