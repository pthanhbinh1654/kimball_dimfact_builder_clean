<script setup lang="ts">
defineOptions({ name: 'ModelFilesView' })
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { deleteModelFile, fetchModelFiles } from '@/api'
import { useConnectionStore } from '@/stores/connection'
import type { ModelFileTopic } from '@/types'

const router = useRouter()
const conn = useConnectionStore()

const loading = ref(false)
const error = ref('')
const deletingPath = ref('')
const topics = ref<ModelFileTopic[]>([])
const activeTopic = ref<'staging' | 'dimension' | 'fact'>('staging')

const topicOrder: Array<'staging' | 'dimension' | 'fact'> = ['staging', 'dimension', 'fact']

const activeTopicData = computed(() => topics.value.find((t) => t.id === activeTopic.value) || null)

function formatTime(iso?: string | null): string {
  if (!iso) return ''
  try {
    return new Date(iso).toLocaleString()
  } catch {
    return iso
  }
}

function ensureActiveTab() {
  const hasCurrent = topics.value.some((t) => t.id === activeTopic.value)
  if (hasCurrent) return
  const first = topicOrder.find((id) => topics.value.some((t) => t.id === id))
  if (first) activeTopic.value = first
}

async function loadModelFiles() {
  if (!conn.connected) {
    topics.value = []
    return
  }
  loading.value = true
  error.value = ''
  try {
    const { data } = await fetchModelFiles()
    topics.value = data.topics || []
    ensureActiveTab()
  } catch (e: any) {
    error.value = e.response?.data?.error ?? e.message ?? 'Không tải được danh sách file model.'
  } finally {
    loading.value = false
  }
}

async function removeFile(topic: 'staging' | 'dimension' | 'fact', filename: string, path: string) {
  const ok = window.confirm(`Xóa file này?\n${path}`)
  if (!ok) return
  deletingPath.value = path
  error.value = ''
  try {
    await deleteModelFile({ topic, filename })
    await loadModelFiles()
  } catch (e: any) {
    error.value = e.response?.data?.error ?? e.message ?? 'Xóa file thất bại.'
  } finally {
    deletingPath.value = ''
  }
}

onMounted(async () => {
  await conn.checkStatus()
  await loadModelFiles()
})
</script>

<template>
  <div class="mf-view">
    <header class="page-hdr">
      <div>
        <h1>Model Files</h1>
        <p>Quản lý file trong <code>models/</code> theo chủ đề: staging, dimension, fact.</p>
      </div>
      <button type="button" class="btn btn-outline btn-sm" :disabled="loading || !conn.connected" @click="loadModelFiles">
        {{ loading ? 'Đang tải…' : 'Làm mới' }}
      </button>
    </header>

    <div v-if="!conn.connected" class="alert-warn">
      ⚠️ Chưa kết nối database. Tab này chỉ hiển thị khi kết nối thành công.
      <button type="button" class="link-btn" @click="router.push('/dashboard')">Kết nối ngay →</button>
    </div>

    <template v-else>
      <p v-if="error" class="error-text">⚠️ {{ error }}</p>

      <section class="card">
        <div class="topic-tabs">
          <button
            v-for="t in topics"
            :key="t.id"
            type="button"
            :class="['tab-btn', { active: activeTopic === t.id }]"
            @click="activeTopic = t.id"
          >
            {{ t.label }} ({{ t.count }})
          </button>
        </div>

        <div v-if="loading" class="empty-hint">Đang tải danh sách file…</div>
        <div v-else-if="!activeTopicData || !activeTopicData.files.length" class="empty-hint">Không có file trong chủ đề này.</div>
        <div v-else class="file-table-wrap">
          <table class="file-table">
            <thead>
              <tr>
                <th>Tên model</th>
                <th>Đường dẫn</th>
                <th>Cập nhật</th>
                <th class="cell-actions">Thao tác</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="f in activeTopicData.files" :key="f.path">
                <td><code>{{ f.name }}</code></td>
                <td><code>{{ f.path.replace(/\\/g, '/') }}</code></td>
                <td>{{ formatTime(f.modified_at ?? undefined) || '-' }}</td>
                <td class="cell-actions">
                  <button
                    type="button"
                    class="btn btn-danger btn-sm"
                    :disabled="deletingPath === f.path"
                    @click="removeFile(f.topic, f.filename, f.path)"
                  >
                    {{ deletingPath === f.path ? 'Đang xóa…' : 'Xóa' }}
                  </button>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>
    </template>
  </div>
</template>

<style scoped>
.mf-view { padding: 24px; width: 100%; }
.page-hdr {
  border-bottom: 3px solid var(--c-primary);
  padding-bottom: 0.75em;
  margin-bottom: 1.25em;
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: 12px;
}
.page-hdr h1 { font-size: 1.45em; margin: 0 0 .1em; color: var(--c-text-bold); }
.page-hdr p { margin: 0; color: var(--c-text-muted); font-size: .82em; }
.card {
  background: var(--c-bg, #fff);
  border: 1px solid var(--c-border);
  border-radius: 10px;
  padding: 14px 16px;
}
.topic-tabs { display: flex; gap: 8px; flex-wrap: wrap; margin-bottom: 12px; }
.tab-btn {
  border: 1px solid var(--c-border);
  border-radius: 8px;
  background: var(--c-bg);
  color: var(--c-text-bold);
  padding: 6px 10px;
  cursor: pointer;
  font-size: .82em;
}
.tab-btn.active {
  border-color: var(--c-primary);
  color: var(--c-primary);
  background: rgba(245, 106, 106, .08);
  font-weight: 700;
}
.file-table-wrap { overflow-x: auto; }
.file-table { width: 100%; border-collapse: collapse; font-size: .84em; }
.file-table th, .file-table td { border-bottom: 1px solid var(--c-border); padding: 8px 6px; text-align: left; }
.file-table th { font-size: .72em; text-transform: uppercase; letter-spacing: .06em; color: var(--c-text-muted); }
.cell-actions { width: 110px; text-align: right !important; }
.empty-hint { color: var(--c-text-muted); font-size: .85em; padding: 8px 0; }
.error-text { color: var(--c-danger); margin: 0 0 10px; font-size: .85em; }
.alert-warn {
  display: flex;
  align-items: center;
  gap: 10px;
  background: rgba(245, 106, 106, 0.07);
  border: 1px solid rgba(245, 106, 106, 0.25);
  border-radius: 8px;
  padding: 10px 14px;
  font-size: 0.85em;
  color: var(--c-danger);
  margin-bottom: 1em;
}
.link-btn {
  background: none;
  border: none;
  color: var(--c-primary);
  font-weight: 600;
  cursor: pointer;
  font-size: 1em;
}
</style>
