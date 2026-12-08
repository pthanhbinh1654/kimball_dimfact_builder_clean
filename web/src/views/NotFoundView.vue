<script setup lang="ts">
import { useRoute, useRouter } from 'vue-router'

const route = useRoute()
const router = useRouter()

function goDashboard() {
  router.push('/dashboard')
}

function goBack() {
  if (window.history.length > 1) {
    router.back()
  } else {
    router.push('/dashboard')
  }
}
</script>

<template>
  <section class="not-found-view">
    <div class="card not-found-card">
      <div class="not-found-code">404</div>
      <h1>Không tìm thấy trang</h1>
      <p class="not-found-desc">
        Đường dẫn <code>{{ route.fullPath }}</code> không tồn tại trong hệ thống Dimfact hoặc đã được di chuyển.
      </p>
      <div class="not-found-actions">
        <button type="button" class="btn btn-primary" @click="goDashboard">
          Về trang Dashboard
        </button>
        <button type="button" class="btn btn-outline" @click="goBack">
          Quay lại trang trước
        </button>
      </div>
    </div>
  </section>
</template>

<style scoped>
.not-found-view {
  display: flex;
  align-items: center;
  justify-content: center;
  min-height: 70vh;
  padding: 2rem 0;
}

.not-found-card {
  width: 100%;
  max-width: 540px;
  text-align: center;
  padding: 2.5rem 2rem;
}

.not-found-code {
  font-family: 'Roboto Slab', Georgia, serif;
  font-size: 4rem;
  font-weight: 700;
  line-height: 1;
  color: var(--c-primary);
  margin-bottom: 0.75rem;
}

.not-found-card h1 {
  font-size: 1.5rem;
  margin-bottom: 0.75rem;
}

.not-found-desc {
  color: var(--c-text);
  margin-bottom: 1.75rem;
  word-break: break-word;
}

.not-found-desc code {
  background: var(--c-bg-code);
  border: 1px solid var(--c-border);
  border-radius: var(--radius-sm);
  padding: 2px 6px;
  font-size: 0.9em;
  color: var(--c-text-bold);
}

.not-found-actions {
  display: flex;
  flex-wrap: wrap;
  justify-content: center;
  gap: 0.75rem;
}
</style>
