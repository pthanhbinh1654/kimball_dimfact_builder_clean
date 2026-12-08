<script setup lang="ts">
import { ref, onMounted, onUnmounted, computed, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useTheme } from '@/composables/useTheme'
import { useConnectionStore } from '@/stores/connection'
import { GATED_PATHS } from '@/router'

const route = useRoute()
const router = useRouter()
const { theme, toggle } = useTheme()
const conn = useConnectionStore()

const inactive = ref(false)
const mobileMenuOpen = ref(false)
const isMobile = ref(typeof window !== 'undefined' ? window.innerWidth <= 768 : false)
const desktopCollapsed = computed(() => inactive.value && !isMobile.value)

let mobileMq: MediaQueryList | null = null
function syncMobileState(e?: MediaQueryListEvent) {
  isMobile.value = e ? e.matches : (mobileMq?.matches ?? window.innerWidth <= 768)
  if (isMobile.value) {
    mobileMenuOpen.value = false
  }
}

const navBlocked = computed(
  () => !conn.connected || !conn.workspaceReady,
)

onMounted(() => {
  conn.checkStatus()
  if (typeof window !== 'undefined' && typeof window.matchMedia === 'function') {
    mobileMq = window.matchMedia('(max-width: 768px)')
    syncMobileState()
    mobileMq.addEventListener('change', syncMobileState)
  }
})

onUnmounted(() => {
  mobileMq?.removeEventListener('change', syncMobileState)
})

watch(
  () => route.fullPath,
  () => {
    mobileMenuOpen.value = false
  },
)

const navItems = [
  { path: '/dashboard', label: 'Dashboard', icon: '📊' },
  { path: '/staging', label: 'Staging Builder', icon: '📥' },
  { path: '/dimension', label: 'Dimension', icon: '🧊' },
  { path: '/fact', label: 'Fact Table', icon: '📐' },
  { path: '/models', label: 'Model Files', icon: '🗂️' },
  { path: '/dbt-runner', label: 'Chạy dbt SQL', icon: '🧪' },
  { path: '/pipeline', label: 'Pipeline & Lineage', icon: '🔀' },
  { path: '/governance', label: 'Governance', icon: '🏛️' },
]

function isPathBlocked(path: string): boolean {
  return navBlocked.value && GATED_PATHS.includes(path as (typeof GATED_PATHS)[number])
}

function onNavClick(e: MouseEvent, path: string) {
  mobileMenuOpen.value = false
  if (isPathBlocked(path)) {
    e.preventDefault()
    router.push({ path: '/dashboard', query: { setup: '1' } })
  }
}
</script>

<template>
  <aside id="sidebar" :class="{ inactive: desktopCollapsed, 'mobile-open': mobileMenuOpen }">
    <!-- Mobile compact top bar (<=768px only) -->
    <div class="mobile-bar">
      <div class="mobile-brand">
        <span class="brand-icon">⚙️</span>
        <div class="brand-info">
          <strong>Dimfact</strong>
          <small>DW Generator</small>
        </div>
        <div :class="['db-badge', conn.connected ? 'db-ok' : 'db-off']">
          <span>●</span>
          <span>{{ conn.connected ? (conn.configInfo?.database ?? 'Connected') : 'Not connected' }}</span>
        </div>
      </div>
      <button
        type="button"
        class="mobile-menu-btn"
        :aria-expanded="mobileMenuOpen"
        aria-controls="sidebar-nav-panel"
        @click="mobileMenuOpen = !mobileMenuOpen"
      >
        {{ mobileMenuOpen ? '✕ Đóng' : '☰ Menu' }}
      </button>
    </div>

    <div
      id="sidebar-nav-panel"
      class="inner"
      :inert="desktopCollapsed ? true : undefined"
      :aria-hidden="desktopCollapsed ? 'true' : undefined"
    >
      <div class="sidebar-sticky-top">
        <!-- Brand + DB status (desktop) -->
        <section class="brand-section desktop-brand">
          <div class="brand-row">
            <span class="brand-icon">⚙️</span>
            <div class="brand-info">
              <strong>Dimfact</strong>
              <small>DW Generator</small>
            </div>
          </div>
          <div :class="['db-badge', conn.connected ? 'db-ok' : 'db-off']">
            <span>●</span>
            <span>{{ conn.connected ? (conn.configInfo?.database ?? 'Connected') : 'Not connected' }}</span>
          </div>
        </section>

        <!-- Navigation -->
        <nav id="menu" aria-label="Điều hướng chính">
          <div class="section-heading">Navigation</div>
          <ul>
            <li v-for="item in navItems" :key="item.path">
              <router-link
                :to="item.path"
                :class="{
                  active: route.path === item.path,
                  'nav-link-blocked': isPathBlocked(item.path),
                }"
                :title="isPathBlocked(item.path) ? 'Kết nối database trên Dashboard để mở mục này' : item.label"
                @click="onNavClick($event, item.path)"
              >
                <span class="nav-icon">{{ item.icon }}</span>
                <span class="nav-label">{{ item.label }}</span>
              </router-link>
            </li>
          </ul>
        </nav>
      </div>

      <!-- Footer -->
      <footer class="sidebar-footer">
        <button type="button" class="theme-btn" @click="toggle">
          {{ theme === 'light' ? '🌙 Dark Mode' : '☀️ Light Mode' }}
        </button>
        <p class="copyright">&copy; 2026 Dimfact</p>
      </footer>
    </div>

    <!-- Collapse toggle (desktop) -->
    <button
      type="button"
      class="sidebar-toggle"
      :aria-expanded="!inactive"
      :aria-label="inactive ? 'Mở thanh điều hướng' : 'Thu gọn thanh điều hướng'"
      :title="inactive ? 'Expand sidebar' : 'Collapse sidebar'"
      @click="inactive = !inactive"
    >
      {{ inactive ? '›' : '‹' }}
    </button>
  </aside>
</template>

<style scoped>
/* ── Sidebar shell ── */
#sidebar {
  flex-shrink: 0;
  width: var(--sidebar-width);
  background: var(--c-bg-sidebar);
  border-right: 1px solid var(--c-border-solid);
  min-height: 100vh;
  height: 100vh;
  position: fixed;
  left: 0;
  top: 0;
  bottom: 0;
  display: flex;
  flex-direction: column;
  transition: transform 0.35s ease, box-shadow 0.35s ease;
  z-index: 200;
}
#sidebar.inactive {
  transform: translateX(-100%);
  border-right-color: transparent;
}

.mobile-bar {
  display: none;
}

/* ── Inner padding ── */
.inner {
  padding: 1.5em 1.25em;
  flex: 1;
  display: flex;
  flex-direction: column;
  gap: 0;
  overflow-y: auto;
}
#sidebar.inactive .inner {
  visibility: hidden;
}

.sidebar-sticky-top {
  position: sticky;
  top: 0;
  z-index: 5;
  background: var(--c-bg-sidebar);
}

/* Divider between sections */
.inner > * {
  border-bottom: 1px solid var(--c-border);
  padding-bottom: 1.25em;
  margin-bottom: 1.25em;
}
.inner > *:last-child {
  border-bottom: none;
  padding-bottom: 0;
  margin-bottom: 0;
}

/* ── Brand ── */
.brand-row {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-bottom: 10px;
}
.brand-icon { font-size: 1.5em; }
.brand-info strong {
  display: block;
  font-size: 1em;
  font-weight: 700;
  color: var(--c-text-bold);
  font-family: 'Roboto Slab', Georgia, serif;
  line-height: 1.2;
}
.brand-info small {
  font-size: 0.72em;
  color: var(--c-text-muted);
}

.db-badge {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 0.75em;
  font-weight: 600;
  padding: 4px 10px;
  border-radius: 20px;
  white-space: nowrap;
}
.db-ok {
  background: rgba(73, 191, 157, 0.16);
  color: var(--c-success);
}
.db-off {
  background: var(--c-badge-off-bg);
  color: var(--c-badge-off-text);
}

/* ── Nav section heading ── */
.section-heading {
  font-size: 0.65em;
  font-weight: 700;
  text-transform: uppercase;
  letter-spacing: 0.18em;
  color: var(--c-text-muted);
  margin-bottom: 0.75em;
  padding-bottom: 0.4em;
  border-bottom: 2px solid var(--c-primary);
  display: inline-block;
}

/* ── Nav links ── */
#menu ul {
  list-style: none;
  margin: 0;
  padding: 0;
}
#menu li { margin: 0; }
#menu li a {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 8px 10px;
  border-radius: var(--radius-sm);
  color: var(--c-nav-text);
  font-size: 0.88em;
  font-weight: 500;
  text-decoration: none;
  border-left: 3px solid transparent;
  transition: background 0.18s, color 0.18s, border-color 0.18s;
}
#menu li a.nav-link-blocked {
  opacity: 0.55;
  cursor: not-allowed;
}
#menu li a:hover {
  background: rgba(245, 106, 106, 0.1);
  color: var(--c-primary);
  border-left-color: rgba(245, 106, 106, 0.45);
}
#menu li a.active {
  background: rgba(245, 106, 106, 0.12);
  color: var(--c-primary);
  border-left-color: var(--c-primary);
  font-weight: 600;
}
.nav-icon { font-size: 1em; flex-shrink: 0; }

/* ── Footer ── */
.sidebar-footer { margin-top: auto; }
.theme-btn {
  display: flex;
  align-items: center;
  gap: 6px;
  width: 100%;
  justify-content: center;
  padding: 7px 14px;
  background: none;
  border: 1px solid var(--c-border-solid);
  border-radius: var(--radius-sm);
  color: var(--c-text-bold);
  font-size: 0.8em;
  font-weight: 600;
  cursor: pointer;
  margin-bottom: 10px;
  transition: border-color 0.15s, color 0.15s;
}
.theme-btn:hover {
  border-color: var(--c-primary);
  color: var(--c-primary);
}
.copyright {
  font-size: 0.7em;
  color: var(--c-text-muted);
  text-align: center;
  margin: 0;
}

/* ── Collapse toggle ── */
.sidebar-toggle {
  position: absolute;
  top: 1.5em;
  right: -1.85rem;
  width: 1.85rem;
  height: 2.6rem;
  background: var(--c-bg-card);
  border: 1px solid var(--c-border-solid);
  border-left: none;
  border-radius: 0 var(--radius-sm) var(--radius-sm) 0;
  font-size: 1.1em;
  font-weight: 700;
  color: var(--c-text-bold);
  cursor: pointer;
  z-index: 201;
  transition: color 0.15s, border-color 0.15s, background 0.15s;
  line-height: 1;
  box-shadow: 2px 2px 6px rgba(0, 0, 0, 0.12);
}
.sidebar-toggle:hover {
  color: var(--c-primary);
  border-color: var(--c-primary);
}

@media (max-width: 768px) {
  #sidebar {
    width: 100%;
    min-height: auto;
    height: auto;
    position: sticky;
    top: 0;
    border-right: none;
    border-bottom: 1px solid var(--c-border-solid);
    transform: none;
    transition: none;
  }
  #sidebar.inactive {
    transform: none;
    border-right-color: transparent;
  }
  .mobile-bar {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 10px;
    padding: 0.75rem 1rem;
    background: var(--c-bg-sidebar);
  }
  .mobile-brand {
    display: flex;
    align-items: center;
    gap: 10px;
    min-width: 0;
    flex-wrap: wrap;
  }
  .mobile-menu-btn {
    padding: 6px 12px;
    border: 1px solid var(--c-border-solid);
    border-radius: var(--radius-sm);
    background: var(--c-bg-card);
    color: var(--c-text-bold);
    font-size: 0.84em;
    font-weight: 600;
    white-space: nowrap;
    flex-shrink: 0;
  }
  .mobile-menu-btn:hover {
    border-color: var(--c-primary);
    color: var(--c-primary);
  }
  .desktop-brand {
    display: none;
  }
  .inner {
    display: none;
    padding: 1rem;
    border-top: 1px solid var(--c-border);
  }
  #sidebar.inactive .inner {
    visibility: visible;
  }
  #sidebar.mobile-open .inner {
    display: flex;
  }
  .sidebar-sticky-top {
    position: static;
  }
  .sidebar-toggle {
    display: none;
  }
}
</style>
