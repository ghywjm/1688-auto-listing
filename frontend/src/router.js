import { createRouter, createWebHashHistory } from 'vue-router';

export function buildRouter(views) {
  return createRouter({
    history: createWebHashHistory(),
    routes: [
      { path: '/', redirect: '/tasks' },
      // 正式入口使用已确认的样本视觉与真实 API。
      { path: '/tasks', name: 'tasks', component: views.sampleTasks },
      { path: '/create', name: 'create', component: views.sampleCreate },
      { path: '/task/:taskId', name: 'task', component: views.sampleTask },
      { path: '/operations', name: 'operations', component: views.sampleOperations },
      // 兼容此前已经暴露的真实页面地址。
      { path: '/live/tasks', name: 'live-tasks', component: views.tasks },
      { path: '/live/create', name: 'live-create', component: views.create },
      { path: '/live/task/:taskId', name: 'live-task', component: views.task },
      { path: '/live/operations', name: 'live-operations', component: views.operations },
      { path: '/preview/tasks', name: 'preview-tasks', component: views.sampleTasks },
      { path: '/preview/create', name: 'preview-create', component: views.sampleCreate },
      { path: '/preview/task/:taskId', name: 'preview-task', component: views.sampleTask },
      { path: '/preview/operations', name: 'preview-operations', component: views.sampleOperations },
      { path: '/:pathMatch(.*)*', redirect: '/tasks' },
    ],
    scrollBehavior() {
      return { top: 0 };
    },
  });
}
