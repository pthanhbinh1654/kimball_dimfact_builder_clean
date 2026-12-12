<script setup lang="ts">
import type { LineageNode } from '@/api/v2'

export interface RelatedLink {
  id: string
  label: string
  keys: string[]
}

defineProps<{
  node: LineageNode
  upstream: RelatedLink[]
  downstream: RelatedLink[]
}>()

const emit = defineEmits<{
  select: [id: string]
}>()
</script>

<template>
  <div class="card inspector">
    <div class="detail-head">
      <div>
        <h2>{{ node.label }}</h2>
        <p v-if="node.path" class="muted">Tệp: <code>{{ node.path }}</code></p>
      </div>
      <span class="badge badge-accent">{{ node.layer }}</span>
    </div>

    <div class="grid-2" style="margin-top: 12px">
      <div>
        <h3 class="mini-title">Lấy dữ liệu từ ({{ upstream.length }})</h3>
        <div class="pill-wrap">
          <button
            v-for="u in upstream"
            :key="u.id"
            type="button"
            class="jump-pill"
            :title="u.keys.join(' | ')"
            @click="emit('select', u.id)"
          >
            <span>{{ u.label }}</span>
            <code v-if="u.keys.length > 0" class="key-hint">{{ u.keys[0] }}</code>
          </button>
          <span v-if="upstream.length === 0" class="muted">Bảng nguồn gốc</span>
        </div>
      </div>
      <div>
        <h3 class="mini-title">Cung cấp dữ liệu cho ({{ downstream.length }})</h3>
        <div class="pill-wrap">
          <button
            v-for="d in downstream"
            :key="d.id"
            type="button"
            class="jump-pill downstream"
            :title="d.keys.join(' | ')"
            @click="emit('select', d.id)"
          >
            <span>{{ d.label }}</span>
            <code v-if="d.keys.length > 0" class="key-hint">{{ d.keys[0] }}</code>
          </button>
          <span v-if="downstream.length === 0" class="muted">Bảng đầu ra cuối (sẵn sàng cho BI)</span>
        </div>
      </div>
    </div>

    <div v-if="node.columns.length > 0" style="margin-top: 14px">
      <h3 class="mini-title">Cột đầu ra ({{ node.columns.length }})</h3>
      <div class="pill-wrap">
        <code v-for="c in node.columns" :key="c" class="col-pill">{{ c }}</code>
      </div>
    </div>
  </div>
</template>

<style scoped>
.inspector {
  margin-top: 16px;
}
.detail-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
}
.mini-title {
  font-size: 13px;
  margin-bottom: 6px;
}
.pill-wrap {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
.jump-pill {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 4px 9px;
  border-radius: 6px;
  border: 1px solid var(--border);
  background: var(--surface-2);
  color: var(--text);
  font-size: 12.5px;
  font-weight: 600;
  cursor: pointer;
}
.jump-pill:hover {
  border-color: var(--accent);
}
.jump-pill.downstream {
  border-color: var(--accent);
  background: var(--accent-soft);
  color: var(--accent);
}
.key-hint {
  font-size: 11px;
  font-weight: 500;
  opacity: 0.85;
}
.col-pill {
  font-size: 12px;
  padding: 2px 7px;
  border-radius: 4px;
  background: var(--surface-2);
  border: 1px solid var(--border);
}
</style>
