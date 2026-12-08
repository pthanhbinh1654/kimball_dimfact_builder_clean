<template>
  <section class="card not-found">
    <h1>404 — Không tìm thấy trang</h1>
    <p class="muted">Đường dẫn bạn truy cập không nằm trong 4 bước của Dimfact V2.</p>
    <RouterLink to="/sources" class="btn btn-primary">Quay về Bước 1: Nguồn dữ liệu</RouterLink>
  </section>
</template>

<style scoped>
.not-found {
  max-width: 520px;
  margin: 48px auto;
  text-align: center;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 12px;
  padding: 32px;
}
</style>
