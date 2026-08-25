import { createRouter, createWebHashHistory } from 'vue-router';

export function buildRouter(views) {
  return createRouter({
    history: createWebHashHistory(),
    routes: [
      { path: '/', redirect: '/tasks' },
      { path: '/tasks', name: 'tasks', component: views.tasks },
      { path: '/create', name: 'create', component: views.create },
      { path: '/shops', name: 'shops', component: views.shops },
      { path: '/task/:taskId', name: 'task', component: views.task },
      { path: '/operations', name: 'operations', component: views.operations },
      { path: '/:pathMatch(.*)*', redirect: '/tasks' },
    ],
    scrollBehavior() {
      return { top: 0 };
    },
  });
}
