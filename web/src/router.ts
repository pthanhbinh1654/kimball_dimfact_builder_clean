import { createRouter, createWebHistory } from 'vue-router'
import SourcesView from '@/views/SourcesView.vue'
import ModelsView from '@/views/ModelsView.vue'
import RunView from '@/views/RunView.vue'
import LineageView from '@/views/LineageView.vue'
import NotFoundView from '@/views/NotFoundView.vue'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', redirect: '/sources' },
    { path: '/sources', name: 'sources', component: SourcesView },
    { path: '/models', name: 'models', component: ModelsView },
    { path: '/run', name: 'run', component: RunView },
    { path: '/lineage', name: 'lineage', component: LineageView },
    { path: '/:pathMatch(.*)*', name: 'not-found', component: NotFoundView },
  ],
})

export default router
