<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useRoute } from 'vue-router'
import { useStudioStore } from '@/stores/studio'

const route = useRoute()
const studio = useStudioStore()
const isDark = ref(false)

const steps = [
  { path: '/sources', num: '1', label: 'Nguồn dữ liệu' },
  { path: '/models', num: '2', label: 'Mô hình' },
  { path: '/run', num: '3', label: 'Chạy & Kiểm tra' },
  { path: '/lineage', num: '4', label: 'Sơ đồ' },
]

function applyTheme(dark: boolean) {
  isDark.value = dark
  document.documentElement.setAttribute('data-theme', dark ? 'dark' : 'light')
  localStorage.setItem('dimfact_v2_theme', dark ? 'dark' : 'light')
}

function toggleTheme() {
  applyTheme(!isDark.value)
}

onMounted(() => {
  const saved = localStorage.getItem('dimfact_v2_theme')
  applyTheme(saved === 'dark')
})
</script>

<template>
  <header class="topbar">
    <div class="topbar-inner">
      <RouterLink to="/sources" class="brand">
        <span class="brand-logo">D2</span>
        <span class="brand-text">
          <strong>Dimfact</strong>
          <small>Visual dbt Studio</small>
        </span>
      </RouterLink>

      <nav class="step-nav" aria-label="Quy trình 4 bước">
        <RouterLink
          v-for="s in steps"
          :key="s.path"
          :to="s.path"
          class="step-link"
          :class="{ active: route.path === s.path }"
        >
          <span class="step-num">{{ s.num }}</span>
          <span>{{ s.label }}</span>
          <span v-if="s.path === '/models' && studio.models.length > 0" class="step-count">
            {{ studio.models.length }}
          </span>
        </RouterLink>
      </nav>

      <div class="topbar-right">
        <span v-if="studio.connected && studio.connection" class="conn-pill ok">
          <span class="dot" />
          {{ studio.connection.db_type.toUpperCase() }} · {{ studio.connection.database }}
        </span>
        <span v-else class="conn-pill off">
          <span class="dot" />
          Chưa kết nối
        </span>

        <button
          type="button"
          class="btn btn-sm"
          :aria-label="isDark ? 'Chuyển sang giao diện sáng' : 'Chuyển sang giao diện tối'"
          @click="toggleTheme"
        >
          {{ isDark ? '☀ Sáng' : '☾ Tối' }}
        </button>
      </div>
    </div>
  </header>
</template>

<style scoped>
.topbar {
  position: sticky;
  top: 0;
  z-index: 30;
  background: var(--surface);
  border-bottom: 1px solid var(--border);
}
.topbar-inner {
  max-width: 1360px;
  margin: 0 auto;
  padding: 10px 24px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 14px;
  flex-wrap: wrap;
}
.brand {
  display: inline-flex;
  align-items: center;
  gap: 10px;
  color: var(--text);
}
.brand-logo {
  width: 32px;
  height: 32px;
  border-radius: 8px;
  background: var(--accent);
  color: #fff;
  font-weight: 800;
  font-size: 13px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
}
[data-theme='dark'] .brand-logo {
  color: #0b1120;
}
.brand-text {
  display: flex;
  flex-direction: column;
  line-height: 1.15;
}
.brand-text small {
  font-size: 11px;
  color: var(--text-muted);
}
.step-nav {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}
.step-link {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  padding: 6px 12px;
  border-radius: 8px;
  font-size: 13.5px;
  font-weight: 600;
  color: var(--text-muted);
  border: 1px solid transparent;
  transition: all 0.15s ease;
}
.step-link:hover {
  background: var(--surface-2);
  color: var(--text);
}
.step-link.active {
  background: var(--accent-soft);
  color: var(--accent);
  border-color: var(--accent);
}
.step-num {
  width: 20px;
  height: 20px;
  border-radius: 50%;
  background: var(--surface-2);
  font-size: 11.5px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
}
.step-link.active .step-num {
  background: var(--accent);
  color: #fff;
}
[data-theme='dark'] .step-link.active .step-num {
  color: #0b1120;
}
.step-count {
  padding: 1px 6px;
  border-radius: 999px;
  background: var(--accent);
  color: #fff;
  font-size: 11px;
}
[data-theme='dark'] .step-count {
  color: #0b1120;
}
.topbar-right {
  display: flex;
  align-items: center;
  gap: 10px;
}
.conn-pill {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 4px 10px;
  border-radius: 999px;
  font-size: 12px;
  font-weight: 600;
}
.conn-pill.ok {
  background: var(--success-soft);
  color: var(--success);
}
.conn-pill.off {
  background: var(--surface-2);
  color: var(--text-muted);
}
.dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: currentColor;
}
@media (max-width: 820px) {
  .topbar-inner {
    padding: 10px 14px;
  }
}
</style>
