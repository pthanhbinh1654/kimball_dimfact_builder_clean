import { createRouter, createWebHistory } from 'vue-router'
import { useConnectionStore } from '@/stores/connection'

const GATED_PATHS = ['/staging', '/dimension', '/fact', '/models', '/dbt-runner']

const router = createRouter({
  history: createWebHistory(),
  routes: [
    {
      path: '/',
      redirect: '/dashboard',
    },
    {
      path: '/dashboard',
      name: 'Dashboard',
      component: () => import('@/views/DashboardView.vue'),
    },
    {
      path: '/staging',
      name: 'Staging',
      component: () => import('@/views/StagingView.vue'),
    },
    {
      path: '/dimension',
      name: 'Dimension',
      component: () => import('@/views/DimensionView.vue'),
    },
    {
      path: '/fact',
      name: 'Fact',
      component: () => import('@/views/FactView.vue'),
    },
    {
      path: '/dbt-runner',
      name: 'DbtRunnerView',
      component: () => import('@/views/DbtRunnerView.vue'),
    },
    {
      path: '/models',
      name: 'ModelFilesView',
      component: () => import('@/views/ModelFilesView.vue'),
    },
    {
      path: '/pipeline',
      name: 'PipelineView',
      component: () => import('@/views/PipelineView.vue'),
    },
  ],
})

router.beforeEach(async (to) => {
  if (!GATED_PATHS.includes(to.path)) return true
  const conn = useConnectionStore()
  await conn.checkStatus()
  if (!conn.connected || !conn.workspaceReady) {
    return { path: '/dashboard', query: { ...to.query, setup: '1' } }
  }
  return true
})

export default router
