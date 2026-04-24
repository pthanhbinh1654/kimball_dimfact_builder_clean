<script setup lang="ts">
import { ref, onMounted, computed } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useTheme } from '@/composables/useTheme'
import { useConnectionStore } from '@/stores/connection'

const route = useRoute()
const router = useRouter()
const { theme, toggle } = useTheme()
const conn = useConnectionStore()

const inactive = ref(false)

const navBlocked = computed(
  () => !conn.connected || !conn.workspaceReady,
)

onMounted(() => {
  conn.checkStatus()
})

const navItems = [
  { path: '/dashboard', label: 'Dashboard', icon: '📊' },
  { path: '/staging', label: 'Staging Builder', icon: '📥' },
  { path: '/dimension', label: 'Dimension', icon: '🧊' },
  { path: '/fact', label: 'Fact Table', icon: '📐' },
  { path: '/models', label: 'Model Files', icon: '🗂️' },
  { path: '/dbt-runner', label: 'Chạy dbt SQL', icon: '🧪' },
]

function onNavClick(e: MouseEvent, path: string) {
  if (path === '/dashboard') return
  if (navBlocked.value) {
    e.preventDefault()
    router.push({ path: '/dashboard', query: { setup: '1' } })
  }
}
</script>

<template>
  <div id="sidebar" :class="{ inactive }">
    <div class="inner">

      <div class="sidebar-sticky-top">
        <!-- Brand + DB status -->
        <section class="brand-section">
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
        <nav id="menu">
          <div class="section-heading">Navigation</div>
          <ul>
            <li v-for="item in navItems" :key="item.path">
              <router-link
                :to="item.path"
                :class="{
                  active: route.path === item.path,
                  'nav-link-blocked': navBlocked && item.path !== '/dashboard',
                }"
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
        <button class="theme-btn" @click="toggle">
          {{ theme === 'light' ? '🌙 Dark Mode' : '☀️ Light Mode' }}
        </button>
        <p class="copyright">&copy; 2026 Dimfact</p>
      </footer>

    </div>

    <!-- Collapse toggle -->
    <button class="sidebar-toggle" @click="inactive = !inactive" :title="inactive ? 'Expand' : 'Collapse'">
      {{ inactive ? '›' : '‹' }}
    </button>
  </div>
</template>

<style scoped>
/* ── Sidebar shell ── */
#sidebar {
  flex-shrink: 0;
  width: var(--sidebar-width);
  background: var(--c-bg-sidebar);
  border-right: 1px solid var(--c-border);
  min-height: 100vh;
  height: 100vh;
  position: fixed;
  left: 0;
  top: 0;
  bottom: 0;
  display: flex;
  flex-direction: column;
  transition: transform 0.45s ease, box-shadow 0.45s ease;
  z-index: 200;
}
#sidebar.inactive {
  transform: translateX(calc(-1 * (var(--sidebar-width) - 1.6em)));
}

/* ── Inner padding ── */
.inner {
  padding: 1.75em 1.5em;
  flex: 1;
  display: flex;
  flex-direction: column;
  gap: 0;
  overflow-y: auto;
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
  padding-bottom: 1.5em;
  margin-bottom: 1.5em;
}
.inner > *:last-child {
  border-bottom: none;
  padding-bottom: 0;
  margin-bottom: 0;
}

/* ── Brand ── */
.brand-section { }
.brand-row {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-bottom: 10px;
}
.brand-icon { font-size: 1.6em; }
.brand-info strong {
  display: block;
  font-size: 1em;
  font-weight: 700;
  color: var(--c-text-bold, #3d4449);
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
  gap: 5px;
  font-size: 0.72em;
  font-weight: 600;
  padding: 3px 10px;
  border-radius: 20px;
}
.db-ok  { background: rgba(73,191,157,0.12); color: var(--c-success); }
.db-off { background: rgba(210,215,217,0.25); color: var(--c-text-muted); }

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
  opacity: 0.45;
  cursor: not-allowed;
}
#menu li a:hover {
  background: rgba(245, 106, 106, 0.07);
  color: var(--c-primary);
  border-left-color: rgba(245,106,106,0.4);
}
#menu li a.active {
  background: rgba(245, 106, 106, 0.1);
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
  border: 1px solid var(--c-border);
  border-radius: var(--radius-sm);
  color: var(--c-text);
  font-size: 0.8em;
  font-weight: 500;
  cursor: pointer;
  margin-bottom: 10px;
  transition: border-color 0.15s, color 0.15s;
}
.theme-btn:hover {
  border-color: var(--c-primary);
  color: var(--c-primary);
}
.copyright {
  font-size: 0.68em;
  color: var(--c-text-muted);
  text-align: center;
  margin: 0;
}

/* ── Collapse toggle ── */
.sidebar-toggle {
  position: absolute;
  top: 1.5em;
  right: -1.6em;
  width: 1.6em;
  height: 2.5em;
  background: var(--c-bg-sidebar);
  border: 1px solid var(--c-border);
  border-left: none;
  border-radius: 0 var(--radius-sm) var(--radius-sm) 0;
  font-size: 1em;
  font-weight: 700;
  color: var(--c-text-muted);
  cursor: pointer;
  z-index: 201;
  transition: color 0.15s;
  line-height: 1;
}
.sidebar-toggle:hover { color: var(--c-primary); }

@media (max-width: 768px) {
  #sidebar {
    width: 100%;
    min-height: auto;
    height: auto;
    position: relative;
    border-right: none;
    border-bottom: 1px solid var(--c-border);
  }
  .sidebar-sticky-top {
    position: static;
  }
  .sidebar-toggle { display: none; }
  #sidebar.inactive { transform: none; }
}
</style>
