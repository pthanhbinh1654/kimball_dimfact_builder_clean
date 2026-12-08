<script setup lang="ts">
import { computed, ref } from 'vue'

defineProps<{
  text: string
  example?: string
}>()

const hovered = ref(false)
const pinned = ref(false)
const visible = computed(() => hovered.value || pinned.value)

function handleToggle() {
  pinned.value = !pinned.value
  if (!pinned.value) {
    hovered.value = false
  }
}

function handleBlur() {
  pinned.value = false
  hovered.value = false
}
</script>

<template>
  <span class="help-tip-wrap" @mouseenter="hovered = true" @mouseleave="hovered = false">
    <button
      type="button"
      class="help-tip-btn"
      :aria-label="text"
      :aria-expanded="visible"
      @click.stop="handleToggle"
      @keydown.esc="handleBlur"
      @blur="handleBlur"
    >
      ?
    </button>
    <span v-if="visible" role="tooltip" class="help-tip-pop">
      <span>{{ text }}</span>
      <em v-if="example" class="help-tip-ex">{{ example }}</em>
    </span>
  </span>
</template>

<style scoped>
.help-tip-wrap {
  position: relative;
  display: inline-flex;
  align-items: center;
}
.help-tip-btn {
  width: 18px;
  height: 18px;
  border-radius: 50%;
  border: 1px solid var(--border);
  background: var(--surface-2);
  color: var(--text-muted);
  font-size: 11px;
  font-weight: 700;
  cursor: pointer;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  padding: 0;
}
.help-tip-btn:hover,
.help-tip-btn:focus-visible {
  border-color: var(--accent);
  color: var(--accent);
}
.help-tip-pop {
  position: absolute;
  left: 50%;
  bottom: calc(100% + 8px);
  transform: translateX(-50%);
  width: 260px;
  padding: 9px 11px;
  border-radius: 8px;
  background: var(--code-bg);
  color: var(--code-text);
  font-size: 12px;
  font-weight: 400;
  line-height: 1.45;
  box-shadow: 0 8px 24px rgba(0, 0, 0, 0.25);
  z-index: 40;
  display: flex;
  flex-direction: column;
  gap: 4px;
  pointer-events: none;
}
.help-tip-ex {
  font-style: normal;
  color: #93c5fd;
  font-size: 11.5px;
}
</style>
