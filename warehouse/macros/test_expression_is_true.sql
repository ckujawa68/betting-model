{# Generic test: every row (optionally filtered with `where`) satisfies the expression.
   Works at model level or under a column (the column is only used for naming). #}
{% test expression_is_true(model, expression, column_name=none) %}
select * from {{ model }} where not coalesce(({{ expression }}), false)
{% endtest %}
