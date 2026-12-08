<script setup lang="ts">
import { onMounted } from 'vue'
import TopBar from '@/components/TopBar.vue'
import { useStudioStore } from '@/stores/studio'

const studio = useStudioStore()

onMounted(() => {
  studio.refreshStatus().catch(() => {})
})
</script>

<template>
  <div class="app-root">
    <TopBar />
    <main id="main" class="page-shell">
      <RouterView />
    </main>
  </div>
</template>
