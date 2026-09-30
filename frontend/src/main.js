import { createApp } from 'vue';

import './assets/styles/shared.css';
import { buildRouter } from './router.js';


const WorkspaceFrame = {
  props: { src: { type: String, required: true } },
  template: '<iframe class="static-sample-frame" :src="src" title="Listing Command"></iframe>',
};

const taskView = {
  components: { WorkspaceFrame },
  computed: {
    source() {
      const taskId = this.$route.params.taskId;
      if (!taskId) return '/workbench-sample.html';
      const query = new URLSearchParams({ task_id: taskId });
      if (this.$route.query.session) query.set('session', this.$route.query.session);
      if (this.$route.query.run) query.set('run', this.$route.query.run);
      return `/workbench-sample.html?${query.toString()}`;
    },
  },
  template: '<workspace-frame :src="source" />',
};

const router = buildRouter({
  tasks: {
    components: { WorkspaceFrame },
    template: '<workspace-frame src="/tasks-sample.html" />',
  },
  create: {
    components: { WorkspaceFrame },
    template: '<workspace-frame src="/sample.html" />',
  },
  task: taskView,
  operations: {
    components: { WorkspaceFrame },
    template: '<workspace-frame src="/operations-sample.html" />',
  },
});

createApp({ template: '<router-view />' }).use(router).mount('#app');
