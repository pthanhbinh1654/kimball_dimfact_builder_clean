<script setup lang="ts">
import SideNav from '@/components/layout/TopNav.vue'
import DbtConflictModal from '@/components/common/DbtConflictModal.vue'
</script>

<template>
  <div id="wrapper">
    <!-- Sidebar -->
    <SideNav />

    <!-- Main content -->
    <main id="main">
      <div class="inner">
        <router-view v-slot="{ Component }">
          <keep-alive :include="['StagingView', 'DimensionView', 'FactView']">
            <component :is="Component" />
          </keep-alive>
        </router-view>
      </div>
    </main>
    <DbtConflictModal />
  </div>
</template>

<style scoped>
#wrapper {
  display: flex;
  flex-direction: row;
  min-height: 100vh;
  width: 100%;
  max-width: 100%;
}
#main {
  flex: 1;
  width: 100%;
  max-width: 100%;
  min-width: 0;
  overflow-y: auto;
  background: var(--c-bg);
  padding-left: var(--sidebar-width);
  transition: padding-left 0.35s ease;
}
#sidebar.inactive + #main {
  padding-left: 0;
}
#main > .inner {
  width: 100%;
  max-width: 100%;
  min-width: 0;
  margin: 0;
  padding: 0 clamp(2rem, 3vw, 2.75rem) 2.5rem;
}
@media (max-width: 980px) {
  #main > .inner { padding: 0 1.75rem 2rem; }
}
@media (max-width: 768px) {
  #wrapper { flex-direction: column; }
  #main,
  #sidebar.inactive + #main {
    padding-left: 0;
  }
  #main > .inner { padding: 0 1rem 1.5rem; }
}
</style>
