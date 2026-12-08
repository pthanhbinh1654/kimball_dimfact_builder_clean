import { createRouter, createWebHistory } from 'vue-router'
import { useConnectionStore } from '@/stores/connection'

export const GATED_PATHS = ['/staging', '/dimension', '/fact', '/models', '/dbt-runner'] as const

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
    {
      path: '/governance',
      name: 'GovernanceView',
      component: () => import('@/views/GovernanceView.vue'),
    },
    {
      path: '/:pathMatch(.*)*',
      name: 'NotFound',
      component: () => import('@/views/NotFoundView.vue'),
    },
  ],
})

router.beforeEach(async (to) => {
  if (!GATED_PATHS.includes(to.path as (typeof GATED_PATHS)[number])) return true
  const conn = useConnectionStore()
  await conn.checkStatus()
  if (!conn.connected || !conn.workspaceReady) {
    return { path: '/dashboard', query: { ...to.query, setup: '1' } }
  }
  return true
})

export default router
