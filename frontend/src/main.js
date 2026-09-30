import * as VueRuntime from 'vue';
import { createPinia } from 'pinia';
import {
  ElAlert,
  ElButton,
  ElCard,
  ElCheckbox,
  ElCheckboxGroup,
  ElCol,
  ElDescriptions,
  ElDescriptionsItem,
  ElDialog,
  ElEmpty,
  ElForm,
  ElFormItem,
  ElIcon,
  ElInput,
  ElInputNumber,
  ElLoading,
  ElMessage,
  ElMessageBox,
  ElOption,
  ElPagination,
  ElResult,
  ElRow,
  ElSelect,
  ElStep,
  ElSteps,
  ElSwitch,
  ElTable,
  ElTableColumn,
  ElTag,
  ElUpload,
} from 'element-plus';
import {
  Check,
  CirclePlus,
  Clock,
  Delete,
  Download,
  Edit,
  InfoFilled,
  Loading,
  Picture,
  Plus,
  Refresh,
  Right,
  Setting,
  Tickets,
  Upload,
  Warning,
} from '@element-plus/icons-vue';
import 'element-plus/dist/index.css';
import './assets/styles/shared.css';
import './assets/styles/new-task.css';

const StaticSample = {
  props: { src: { type: String, required: true } },
  template: '<iframe class="static-sample-frame" :src="src" title="Listing Command 页面样本"></iframe>',
};

import { buildRouter } from './router.js';
import { useNavigationStore } from './stores/navigation.js';

// 阶段 5 兼容层：已有页面工厂逐步迁移为 ESM 前，先统一由 Vite 提供运行时。
window.Vue = VueRuntime;
window.ElementPlus = { ElMessage, ElMessageBox };

await import('./utils/state-meta.js');
await import('./utils/storage.js');
await import('./utils/format.js');
await import('./api/client.js');
await import('./components/AppSidebar.js');
await Promise.all([
  import('./pages/TaskList.js'),
  import('./pages/NewTask.js'),
  import('./pages/TaskDetail.js'),
  import('./pages/OperationsConfig.js'),
]);

const router = buildRouter({
  tasks: window.createTaskListApp(),
  create: window.createNewTaskApp(),
  task: window.createTaskDetailApp(),
  operations: window.createOperationsConfigApp(),
  sampleTasks: { components: { StaticSample }, template: '<static-sample src="/tasks-sample.html" />' },
  sampleCreate: { components: { StaticSample }, template: '<static-sample src="/sample.html" />' },
  sampleTask: {
    components: { StaticSample },
    computed: {
      sampleSrc() {
        const taskId = this.$route.params.taskId;
        if (!taskId) return '/workbench-sample.html';
        const query = new URLSearchParams({ task_id: taskId });
        if (this.$route.query.session) query.set('session', this.$route.query.session);
        if (this.$route.query.run) query.set('run', this.$route.query.run);
        return `/workbench-sample.html?${query.toString()}`;
      },
    },
    template: '<static-sample :src="sampleSrc" />',
  },
  sampleOperations: { components: { StaticSample }, template: '<static-sample src="/operations-sample.html" />' },
});
const pinia = createPinia();
const app = VueRuntime.createApp({ template: '<router-view />' });

window.__APP_ROUTER__ = router;
router.afterEach(to => useNavigationStore(pinia).setCurrentRoute(to.fullPath));

app.use(pinia);
app.use(router);
app.use(ElLoading);
const components = [
  ElAlert,
  ElButton,
  ElCard,
  ElCheckbox,
  ElCheckboxGroup,
  ElCol,
  ElDescriptions,
  ElDescriptionsItem,
  ElDialog,
  ElEmpty,
  ElForm,
  ElFormItem,
  ElIcon,
  ElInput,
  ElInputNumber,
  ElOption,
  ElPagination,
  ElResult,
  ElRow,
  ElSelect,
  ElStep,
  ElSteps,
  ElSwitch,
  ElTable,
  ElTableColumn,
  ElTag,
  ElUpload,
];
for (const component of components) {
  app.component(component.name, component);
}
app.use(ElMessageBox);
const icons = {
  Check,
  CirclePlus,
  Clock,
  Delete,
  Download,
  Edit,
  InfoFilled,
  Loading,
  Picture,
  Plus,
  Refresh,
  Right,
  Setting,
  Tickets,
  Upload,
  Warning,
};
for (const [name, component] of Object.entries(icons)) {
  app.component(name, component);
}
app.mount('#app');
