<script setup lang="ts">
import { ref } from 'vue'

withDefaults(defineProps<{
  title?: string
  collapsed?: boolean
}>(), {
  title: 'SQL Preview',
  collapsed: true,
})

const open = ref(false)
</script>

<template>
  <div class="sql-preview" :class="{ open }">
    <button class="sql-preview-toggle" @click="open = !open">
      <span class="toggle-arrow">{{ open ? '▼' : '▶' }}</span>
      {{ title }}
    </button>
    <div v-show="open" class="sql-preview-body">
      <slot />
    </div>
  </div>
</template>

<style scoped>
.sql-preview {
  border: 1px solid var(--c-border);
  border-radius: var(--radius);
  overflow: hidden;
  margin-top: 16px;
}
.sql-preview-toggle {
  width: 100%;
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 10px 16px;
  background: var(--c-bg-sidebar);
  border: none;
  font-weight: 600;
  font-size: 13px;
  color: var(--c-text);
  text-align: left;
}
.sql-preview-toggle:hover {
  background: var(--c-border);
}
.toggle-arrow {
  font-size: 10px;
  width: 14px;
}
.sql-preview-body {
  padding: 0;
}
</style>
