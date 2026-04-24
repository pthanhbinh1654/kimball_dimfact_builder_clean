<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useDbtConflictModalState, finishConflictChoice } from '@/composables/dbtConflict'

const { visible, items } = useDbtConflictModalState()

const renameInput = ref('')
const singleConflict = computed(() => (items.value.length === 1 ? items.value[0] : null))

/** models/dimensions/foo.sql → models/dimensions/{newName}.sql */
const renameTargetPath = computed(() => {
  const c = singleConflict.value
  if (!c?.relative_path) return ''
  const dir = c.relative_path.replace(/\/[^/]+$/, '')
  const n = renameInput.value.trim()
  return `${dir}/${n || '<tên-model>'}.sql`
})

function kindLabel(kind: string): string {
  const k = (kind || '').toLowerCase()
  if (k === 'dimension') return 'Dimension'
  if (k === 'fact') return 'Fact'
  if (k === 'staging') return 'Staging'
  return kind || '—'
}

watch(visible, (v) => {
  if (v) renameInput.value = singleConflict.value ? `${singleConflict.value.name}_new` : ''
})

function onOverwrite() {
  finishConflictChoice('overwrite')
}

function onCancel() {
  finishConflictChoice('cancel')
}

function onSaveAs() {
  const name = renameInput.value.trim()
  if (!name || !singleConflict.value) return
  finishConflictChoice({ renameTo: name })
}
</script>

<template>
  <Teleport to="body">
    <div v-if="visible" class="dcf-overlay" @click.self="onCancel">
      <div class="dcf-dialog card" role="dialog" aria-modal="true" aria-labelledby="dcf-title">
        <h3 id="dcf-title">Trùng file model</h3>
        <p class="dcf-intro">
          Bạn đang lưu nội dung trùng với <strong>file đã có</strong> trong project. Dưới đây là từng cặp
          <em>tên model đang lưu</em> (sẽ ghi vào file cùng tên) và <em>đường dẫn file hiện có</em>.
        </p>

        <div v-for="c in items" :key="c.relative_path" class="dcf-block">
          <div class="dcf-row"><span class="dcf-k">Loại</span> <span class="dcf-v">{{ kindLabel(c.kind) }}</span></div>
          <div class="dcf-row">
            <span class="dcf-k">File hiện có</span>
            <code class="dcf-v dcf-path">{{ c.relative_path }}</code>
          </div>
          <div class="dcf-row dcf-row-stack">
            <div><span class="dcf-k">Tên model đang lưu (trùng)</span> <code class="dcf-v">{{ c.name }}</code></div>
            <p class="dcf-hint">
              Cùng tên → <strong>Ghi đè</strong> thay nội dung file ở trên; <strong>Lưu tên khác</strong> tạo file mới (xem ô bên dưới).
            </p>
          </div>
        </div>

        <div v-if="singleConflict" class="dcf-rename">
          <label for="dcf-rename-input">Tên model mới (lưu thành file khác)</label>
          <p class="dcf-rename-hint">
            File sẽ tạo: <code>{{ renameTargetPath }}</code>
          </p>
          <input id="dcf-rename-input" v-model="renameInput" type="text" autocomplete="off" />
        </div>
        <p v-else class="dcf-note">Nhiều file trùng: chỉ có thể ghi đè tất cả hoặc hủy (không đổi tên từng file trong một bước).</p>

        <div class="dcf-actions">
          <button type="button" class="btn btn-outline" @click="onCancel">Hủy</button>
          <button v-if="singleConflict" type="button" class="btn btn-outline" :disabled="!renameInput.trim()" @click="onSaveAs">
            Lưu tên khác
          </button>
          <button type="button" class="btn btn-primary" @click="onOverwrite">Ghi đè</button>
        </div>
      </div>
    </div>
  </Teleport>
</template>

<style scoped>
.dcf-overlay {
  position: fixed;
  inset: 0;
  z-index: 9999;
  background: rgba(0, 0, 0, 0.45);
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 1rem;
}
.dcf-dialog {
  max-width: 32rem;
  width: 100%;
  padding: 1.25rem 1.5rem;
  background: var(--c-bg-card);
  border: 1px solid var(--c-border);
  border-radius: var(--radius);
  box-shadow: 0 12px 40px rgba(0, 0, 0, 0.18);
}
.dcf-dialog h3 {
  margin: 0 0 0.5rem;
  font-size: 1.1em;
}
.dcf-intro {
  margin: 0 0 0.85rem;
  font-size: 0.88em;
  color: var(--c-text-muted);
  line-height: 1.45;
}
.dcf-block {
  margin: 0 0 1rem;
  padding: 0.65rem 0.75rem;
  border: 1px solid var(--c-border);
  border-radius: 8px;
  background: var(--c-bg);
  font-size: 0.86em;
}
.dcf-row {
  margin-bottom: 0.45rem;
}
.dcf-row:last-child {
  margin-bottom: 0;
}
.dcf-row-stack .dcf-hint {
  margin: 0.35rem 0 0;
  font-size: 0.92em;
  color: var(--c-text-muted);
  line-height: 1.4;
}
.dcf-k {
  font-weight: 600;
  color: var(--c-text-bold);
  margin-right: 0.35em;
}
.dcf-v {
  font-size: 0.95em;
}
.dcf-path {
  display: inline-block;
  margin-top: 0.15rem;
  word-break: break-all;
}
.dcf-rename {
  margin-bottom: 1rem;
}
.dcf-rename-hint {
  margin: 0 0 0.5rem;
  font-size: 0.82em;
  color: var(--c-text-muted);
  word-break: break-all;
}
.dcf-rename label {
  display: block;
  font-size: 0.72em;
  font-weight: 600;
  text-transform: uppercase;
  letter-spacing: 0.06em;
  margin-bottom: 0.35em;
  color: var(--c-text-bold);
}
.dcf-rename input {
  width: 100%;
  box-sizing: border-box;
  padding: 8px 10px;
  border: 1px solid var(--c-border);
  border-radius: 6px;
  background: var(--c-bg);
  color: var(--c-text-bold);
  font-size: 0.9em;
}
.dcf-note {
  font-size: 0.82em;
  color: var(--c-text-muted);
  margin: 0 0 1rem;
}
.dcf-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  justify-content: flex-end;
}
</style>
