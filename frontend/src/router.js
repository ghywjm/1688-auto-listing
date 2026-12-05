import { createRouter, createWebHashHistory } from "vue-router";

export const router = createRouter({
  history: createWebHashHistory(),
  routes: [
    { path: "/", redirect: "/tasks" },
    {
      path: "/tasks",
      name: "tasks",
      component: () => import("./views/TasksView.vue"),
    },
    {
      path: "/create",
      name: "create",
      component: () => import("./views/CreateView.vue"),
    },
    {
      path: "/task/:taskId",
      name: "task",
      component: () => import("./views/WorkbenchView.vue"),
    },
    {
      path: "/workbench",
      name: "workbench",
      component: () => import("./views/WorkbenchView.vue"),
    },
    {
      path: "/operations",
      name: "operations",
      component: () => import("./views/OperationsView.vue"),
    },
    {
      path: "/help",
      name: "help",
      component: () => import("./views/HelpView.vue"),
    },
    { path: "/:pathMatch(.*)*", redirect: "/tasks" },
  ],
  scrollBehavior() {
    return { top: 0 };
  },
});
