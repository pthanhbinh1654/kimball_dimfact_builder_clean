<script setup lang="ts">
defineProps<{ text: string; position?: 'top' | 'bottom' | 'right' | 'left' }>()
</script>

<template>
  <span class="ht-wrap">
    <span class="ht-icon" tabindex="0" role="tooltip" :aria-label="text">?</span>
    <span :class="['ht-pop', `ht-${position ?? 'top'}`]">{{ text }}</span>
  </span>
</template>

<style scoped>
.ht-wrap {
  position: relative;
  display: inline-flex;
  align-items: center;
  vertical-align: middle;
}
.ht-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 16px;
  height: 16px;
  border-radius: 50%;
  background: var(--c-primary, #4682f0);
  color: #fff;
  font-size: 10px;
  font-weight: 700;
  cursor: help;
  line-height: 1;
  flex-shrink: 0;
  margin-left: 4px;
  user-select: none;
}
.ht-pop {
  visibility: hidden;
  opacity: 0;
  position: absolute;
  z-index: 9999;
  background: #1e2535;
  color: #e8eaf6;
  border-radius: 6px;
  padding: 8px 12px;
  font-size: 0.78em;
  font-weight: 400;
  line-height: 1.5;
  width: 240px;
  pointer-events: none;
  transition: opacity 0.15s, visibility 0.15s;
  box-shadow: 0 4px 16px rgba(0,0,0,.25);
  white-space: normal;
}
/* Position variants */
.ht-top    { bottom: calc(100% + 8px); left: 50%; transform: translateX(-50%); }
.ht-bottom { top: calc(100% + 8px);    left: 50%; transform: translateX(-50%); }
.ht-right  { left: calc(100% + 8px);   top: 50%;  transform: translateY(-50%); }
.ht-left   { right: calc(100% + 8px);  top: 50%;  transform: translateY(-50%); }

.ht-wrap:hover .ht-pop,
.ht-wrap:focus-within .ht-pop {
  visibility: visible;
  opacity: 1;
}
</style>
