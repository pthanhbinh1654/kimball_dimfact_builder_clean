-- Chặn full-refresh trên dim SCD2: mất toàn bộ lịch sử, Fact join sai
-- Gọi trong pre_hook của dim SCD2
{% macro full_refresh_scd2_guard() %}
  {% if flags.FULL_REFRESH %}
    {{ exceptions.raise_compiler_error(
      "SCD2 Dimension: --full-refresh SẼ XÓA TOÀN BỘ LỊCH SỬ. "
      "Chỉ dùng khi backup/restore. Để chạy incremental bình thường: bỏ --full-refresh."
    ) }}
  {% else %}
    select 1
  {% endif %}
{% endmacro %}
