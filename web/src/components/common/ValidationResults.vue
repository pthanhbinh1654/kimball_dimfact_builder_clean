<script setup lang="ts">
import type { ValidationResult } from '@/types'

defineProps<{
  items: ValidationResult[]
}>()

function icon(severity: string) {
  switch (severity) {
    case 'FATAL': return '🚫'
    case 'ERROR': return '✗'
    case 'WARNING': return '⚠'
    case 'INFO': return 'ℹ'
    default: return '•'
  }
}

function cssClass(severity: string) {
  switch (severity) {
    case 'FATAL':
    case 'ERROR': return 'validation-error'
    case 'WARNING': return 'validation-warning'
    case 'INFO': return 'validation-info'
    default: return 'validation-info'
  }
}
</script>

<template>
  <div v-if="items.length" class="validation-results">
    <div
      v-for="(v, i) in items"
      :key="i"
      :class="['validation-item', cssClass(v.severity)]"
    >
      <span class="v-icon">{{ icon(v.severity) }}</span>
      <div class="v-body">
        <span class="v-severity">{{ v.severity }}</span>
        <span class="v-rule" v-if="v.rule">[{{ v.rule }}]</span>
        <span class="v-msg">{{ v.message }}</span>
        <div v-if="v.suggestion" class="v-suggestion">💡 {{ v.suggestion }}</div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.validation-results {
  display: flex;
  flex-direction: column;
  gap: 4px;
  margin-top: 12px;
}
.validation-item {
  display: flex;
  gap: 8px;
  padding: 6px 10px;
  border-radius: var(--radius-sm);
  font-size: 12.5px;
  align-items: flex-start;
}
.validation-error {
  background: rgba(231, 76, 60, 0.08);
  color: var(--c-danger);
}
.validation-warning {
  background: rgba(243, 156, 18, 0.08);
  color: var(--c-warning);
}
.validation-info {
  background: var(--c-info-bg);
  color: var(--c-info);
  border: 1px solid var(--c-info-border);
}
.v-icon { font-weight: 700; flex-shrink: 0; }
.v-body { flex: 1; }
.v-severity { font-weight: 700; margin-right: 4px; }
.v-rule { color: var(--c-text-muted); margin-right: 4px; font-size: 11px; }
.v-suggestion {
  margin-top: 2px;
  font-size: 11.5px;
  color: var(--c-text-muted);
}
</style>
