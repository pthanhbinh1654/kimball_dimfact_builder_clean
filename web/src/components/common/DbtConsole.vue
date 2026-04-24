<script setup lang="ts">
defineProps<{
  output: string
  running?: boolean
}>()
</script>

<template>
  <div class="dbt-console">
    <div class="console-header">
      <span>Terminal Output</span>
      <span v-if="running" class="running-indicator">● Running</span>
    </div>
    <pre class="console-body">{{ output || 'No output yet.' }}</pre>
  </div>
</template>

<style scoped>
.dbt-console {
  border: 1px solid var(--c-border);
  border-radius: var(--radius);
  overflow: hidden;
}
.console-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 6px 12px;
  background: #0d1117;
  color: #8b949e;
  font-size: 11px;
  font-weight: 600;
  text-transform: uppercase;
  letter-spacing: 0.5px;
}
.running-indicator {
  color: #f0883e;
  animation: pulse 1.5s ease-in-out infinite;
}
@keyframes pulse {
  0%, 100% { opacity: 1; }
  50% { opacity: 0.4; }
}
.console-body {
  background: #0d1117;
  color: #3fb950;
  font-family: 'JetBrains Mono', 'Fira Code', 'Consolas', monospace;
  font-size: 12px;
  line-height: 1.6;
  padding: 12px 16px;
  margin: 0;
  max-height: 450px;
  overflow-y: auto;
  white-space: pre-wrap;
  word-break: break-all;
}
</style>
