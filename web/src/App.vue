<script setup lang="ts">
import SideNav from '@/components/layout/TopNav.vue'
import DbtConflictModal from '@/components/common/DbtConflictModal.vue'
</script>

<template>
  <div id="wrapper">
    <!-- Sidebar -->
    <SideNav />

    <!-- Main content -->
    <div id="main">
      <div class="inner">
        <router-view v-slot="{ Component }">
          <keep-alive :include="['StagingView', 'DimensionView', 'FactView']">
            <component :is="Component" />
          </keep-alive>
        </router-view>
      </div>
    </div>
    <DbtConflictModal />
  </div>
</template>

<style scoped>
#wrapper {
  display: flex;
  flex-direction: row;
  min-height: 100vh;
}
#main {
  flex: 1;
  min-width: 0;
  overflow-y: auto;
  background: var(--c-bg);
  padding-left: var(--sidebar-width);
  transition: padding-left 0.45s ease;
}
#sidebar.inactive + #main {
  padding-left: 1.6em;
}
#main > .inner {
  width: 100%;
  max-width: none;
  margin: 0;
  padding: 0 clamp(1rem, 2vw, 2.5rem) 2.5rem;
}
@media (max-width: 980px) {
  #main > .inner { padding: 0 1.25rem 2rem; }
}
@media (max-width: 768px) {
  #wrapper { flex-direction: column; }
  #main { padding-left: 0; }
  #main > .inner { padding: 0 1rem 1.5rem; }
}
</style>
