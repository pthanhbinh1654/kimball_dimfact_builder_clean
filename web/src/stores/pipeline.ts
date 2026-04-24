import { defineStore } from 'pinia'
import { ref } from 'vue'
import { runPipeline, fetchPipelineLogs, rerunFailedPipeline } from '@/api'
import type { PipelineLog } from '@/types'

export const usePipelineStore = defineStore('pipeline', () => {
  const runId = ref<string | null>(null)
  const log = ref<PipelineLog | null>(null)
  const running = ref(false)
  const error = ref<string | null>(null)
  let pollTimer: ReturnType<typeof setInterval> | null = null

  async function run(command: string, runTests: boolean) {
    running.value = true
    error.value = null
    log.value = null
    try {
      const { data } = await runPipeline({ command, run_tests: runTests })
      runId.value = data.run_id
      startPolling()
    } catch (e: any) {
      error.value = e.response?.data?.error ?? e.message
      running.value = false
    }
  }

  async function runModel(model: string, runTests: boolean) {
    const m = model.trim()
    if (!m) return
    await run(`dbt run --select ${m}`, runTests)
  }

  async function testModel(model: string) {
    const m = model.trim()
    if (!m) return
    await run(`dbt test --select ${m}`, false)
  }

  async function compileModel(model: string) {
    const m = model.trim()
    if (!m) return
    await run(`dbt compile --select ${m}`, false)
  }

  async function rerunFailed(previousRunId: string) {
    if (!previousRunId) return
    running.value = true
    error.value = null
    log.value = null
    try {
      const { data } = await rerunFailedPipeline(previousRunId)
      runId.value = data.run_id
      startPolling()
    } catch (e: any) {
      error.value = e.response?.data?.error ?? e.message
      running.value = false
    }
  }

  function startPolling() {
    stopPolling()
    pollTimer = setInterval(async () => {
      if (!runId.value) return
      try {
        const { data } = await fetchPipelineLogs(runId.value)
        log.value = data
        if (data.status !== 'running') {
          running.value = false
          stopPolling()
        }
      } catch {
        // keep polling on transient errors
      }
    }, 1500)
  }

  function stopPolling() {
    if (pollTimer) {
      clearInterval(pollTimer)
      pollTimer = null
    }
  }

  return {
    runId,
    log,
    running,
    error,
    run,
    runModel,
    testModel,
    compileModel,
    rerunFailed,
    stopPolling,
  }
})
