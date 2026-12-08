<script setup lang="ts">
import { computed, onBeforeUnmount, ref } from 'vue'
import { useConnectionStore } from '@/stores/connection'
import { useDbStore } from '@/stores/db'

type Context = 'staging' | 'dimension' | 'fact'

interface Props {
  modelValue: { source: string; target: string }
  /** Mỗi chức năng có đầu vào/đầu ra riêng — dựa vào lựa chọn người dùng */
  context?: Context
}

interface Emits {
  'update:modelValue': [value: { source: string; target: string }]
}

const props = withDefaults(defineProps<Props>(), { context: undefined })
const emit = defineEmits<Emits>()

const conn = useConnectionStore()
const db = useDbStore()

const schemaOptions = computed(() => conn.schemas)
const applying = ref(false)

const hints = computed(() => {
  const c = props.context
  if (c === 'staging') return { input: 'đọc raw từ', output: 'ghi stg_* vào' }
  if (c === 'dimension') return { input: 'đọc staging từ', output: 'ghi dim_* vào' }
  if (c === 'fact') return { input: 'đọc staging từ', output: 'ghi fact_* vào' }
  return { input: 'đầu vào', output: 'đầu ra' }
})

const currentCfg = computed(() => (props.context ? (conn.configByContext?.[props.context] ?? {}) : conn.configInfo ?? {}))
const statusMsg = ref('')
const statusError = ref('')
let applyTimer: ReturnType<typeof setTimeout> | null = null

function clearApplyTimer() {
  if (applyTimer) {
    clearTimeout(applyTimer)
    applyTimer = null
  }
}

onBeforeUnmount(() => {
  clearApplyTimer()
})

function scheduleApply(next: { source: string; target: string }) {
  if (!next.source || !next.target) return
  clearApplyTimer()
  applyTimer = setTimeout(() => {
    void applyConfig(next)
  }, 280)
}

function updateSource(value: string) {
  const next = {
    source: value,
    target: props.modelValue.target,
  }
  emit('update:modelValue', {
    source: next.source,
    target: next.target,
  })
  scheduleApply(next)
}

function updateTarget(value: string) {
  const next = {
    source: props.modelValue.source,
    target: value,
  }
  emit('update:modelValue', {
    source: next.source,
    target: next.target,
  })
  scheduleApply(next)
}

async function applyConfig(override?: { source: string; target: string }) {
  const next = override ?? props.modelValue
  if (!next.source || !next.target || applying.value) return
  applying.value = true
  statusError.value = ''
  try {
    await conn.updateOutputConfig(next.target, next.source, props.context)
    await db.refreshAfterSchemaChange(props.context)
    statusMsg.value = `✓ Đã lưu ${hints.value.input} / ${hints.value.output} cho ${props.context || 'mặc định'}.`
    setTimeout(() => {
      statusMsg.value = ''
    }, 2400)
  } catch (e) {
    statusError.value = e instanceof Error ? e.message : 'Không cập nhật được cấu hình schema.'
    console.error('Failed to update schema config:', e)
  } finally {
    applying.value = false
  }
}

function applyNow() {
  void applyConfig()
}
</script>

<template>
  <div class="schema-selector">
    <div class="step-header">Chọn {{ conn.schemaTerm }} (nguồn & đích) <span v-if="props.context" class="context-badge">{{ props.context }}</span></div>
    <div class="field-hint" style="margin-bottom:8px">
      <strong>Đầu vào</strong> ({{ hints.input }}): schema nguồn.<br>
      <strong>Đầu ra</strong> ({{ hints.output }}): schema đích.
    </div>

    <div class="form-row">
      <div class="form-group" style="flex:1">
        <label :for="`schema-source-${props.context}`">{{ conn.sourceSchemaTerm }} — {{ hints.input }}</label>
        <select
          :id="`schema-source-${props.context}`"
          :name="`source_schema_${props.context}`"
          v-model="props.modelValue.source"
          @change="(e: Event) => updateSource((e.target as HTMLSelectElement).value)"
        >
          <option value="">-- Chọn {{ conn.schemaTerm.toLowerCase() }} --</option>
          <option v-for="s in schemaOptions" :key="s" :value="s">{{ s }}</option>
        </select>
      </div>

      <div class="form-group" style="flex:1">
        <label :for="`schema-target-${props.context}`">{{ conn.targetSchemaTerm }} — {{ hints.output }}</label>
        <select
          :id="`schema-target-${props.context}`"
          :name="`target_schema_${props.context}`"
          v-model="props.modelValue.target"
          @change="(e: Event) => updateTarget((e.target as HTMLSelectElement).value)"
        >
          <option value="">-- Chọn {{ conn.schemaTerm.toLowerCase() }} --</option>
          <option v-for="s in schemaOptions" :key="s" :value="s">{{ s }}</option>
        </select>
      </div>

      <div class="form-group" style="flex:0 0 120px">
        <span class="btn-spacer" aria-hidden="true">&nbsp;</span>
        <button
          type="button"
          class="btn btn-primary"
          :disabled="!props.modelValue.source || !props.modelValue.target || applying"
          @click="applyNow"
        >
          {{ applying ? 'Đang áp dụng…' : 'Áp dụng' }}
        </button>
      </div>
    </div>

    <div v-if="statusMsg" class="schema-status schema-ok">
      <small>{{ statusMsg }}</small>
    </div>
    <div v-if="statusError" class="schema-status schema-err">
      <small>⚠️ {{ statusError }}</small>
    </div>

    <div v-if="currentCfg?.source_schema || currentCfg?.schema" class="current-config">
      <small>
        Hiện tại: nguồn = <strong>{{ currentCfg.source_schema }}</strong>, đích = <strong>{{ currentCfg.schema }}</strong>
      </small>
    </div>
  </div>
</template>

<style scoped>
.schema-selector { margin-bottom: 1.5em; }
.context-badge { font-size: 0.7em; opacity: 0.8; margin-left: 6px; }
.step-header { font-size: .7em; font-weight: 700; text-transform: uppercase; letter-spacing: .15em; color: var(--c-text-muted); margin-bottom: .9em; }
.form-row { display: flex; gap: 16px; align-items: flex-end; }
.form-group { display: flex; flex-direction: column; }
.form-group label { font-size: .78em; font-weight: 600; color: var(--c-text-bold); margin-bottom: .3em; text-transform: uppercase; letter-spacing: .05em; }
.form-group select, .form-group input[type="text"] { padding: 7px 10px; border: 1px solid var(--c-border); border-radius: 6px; background: var(--c-bg); color: var(--c-text-bold); font-size: .85em; }
.current-config { margin-top: 8px; color: var(--c-text-muted); }
.schema-status { margin-top: 6px; }
.schema-ok { color: var(--c-success); }
.schema-err { color: var(--c-danger); }
</style>