-- Test: unique(column) where condition. Dùng cho SCD2: unique(nk) where is_current = true
{% test unique_where(model, column_name, where="1=1") %}
select {{ adapter.quote(column_name) }}
from {{ model }}
where {{ where }}
group by {{ adapter.quote(column_name) }}
having count(*) > 1
{% endtest %}
