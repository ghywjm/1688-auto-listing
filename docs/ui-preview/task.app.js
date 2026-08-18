// 静态预览专用：Vue 3 + Element Plus（CDN），所有数据为示例，不发起网络请求。
// STATE_META / RECENT_TASKS 等跨页面共享数据定义在 sidebar.js，此处直接复用，避免重复声明冲突。

const { createApp, ref, reactive, computed, onMounted, onUnmounted } = Vue;
const _iconsLib = window.ElementPlusIconsVue;

const MAIN_FLOW = [
  'CREATED', 'CONTEXT_READY', 'WORKFLOWS_RUNNING', 'RESULTS_READY',
  'DRAFT_READY', 'ASSET_PREPARING', 'READY_FOR_PUBLISH', 'PUBLISHING', 'PUBLISHED',
];
const STEP_LABEL = {
  CREATED: '创建任务', CONTEXT_READY: '上下文就绪', WORKFLOWS_RUNNING: '三路工作流',
  RESULTS_READY: '结果汇合', DRAFT_READY: '草稿就绪', ASSET_PREPARING: '图片/视频上传',
  READY_FOR_PUBLISH: '发布参数就绪', PUBLISHING: '发布中', PUBLISHED: '已发布',
};

// 示例任务（对应 DRAFT_READY，草稿已组装完成，等待用户审查后决定是否准备发布参数）
const TASK = {
  id: 'JOB-2026-0801-004',
  state: 'DRAFT_READY',
  revision: 2,
  created: '2026-07-31 16:55:02',
  updated: '2026-07-31 17:01:20',
  lastError: null,
  workflows: {
    title:  { label: '百炼标题', icon: 'Document',   runId: 'run_8a41f2', refreshed: '17:00:41' },
    image:  { label: 'Coze 图片', icon: 'PictureFilled', runId: 'run_c391e0', refreshed: '17:00:55' },
    attr:   { label: '百炼属性', icon: 'List',        runId: 'run_2fd9b1', refreshed: '17:01:03' },
  },
  draft: {
    attributes: [
      { name: '品牌', value: '无品牌', required: true },
      { name: '材质', value: '棉/涤纶混纺', required: true },
      { name: '适用季节', value: '四季', required: false },
    ],
    skus: [
      { key: '颜色:黑胶贝壳帽', price: '18.50', stock: 500 },
      { key: '颜色:米白渔夫帽', price: '19.90', stock: 320 },
    ],
    images: { main: 5, detail: 8, sku: 2 },
    imageReview: { status: 'NEEDS_REVIEW' },
    videos: {
      main: { videoId: '2313715785724848', source: 'videos/main.mp4' },
      intro: { videoId: '733750266804906', source: 'videos/intro.mp4' },
    },
    intelligentDetail: {
      enabled: false,
      recogniseId: null,
      pageId: null,
      pageContent: null,
      editorUrl: null,
    },
  },
  payload: {
    sha256: 'e3b0c4...c9c9a2',
    operationsSha: '6f2a91...ab0e17',
    issues: [
      { severity: 'error', field: 'payload.publish.result', message: '远程发布响应未确定，禁止自动重试，需人工核对 1688 后台商品状态' },
    ],
  },
  events: [
    { from: 'RESULTS_READY', to: 'DRAFT_READY', time: '2026-07-31 17:01:20' },
    { from: 'WORKFLOWS_RUNNING', to: 'RESULTS_READY', time: '2026-07-31 17:01:05' },
    { from: 'CONTEXT_READY', to: 'WORKFLOWS_RUNNING', time: '2026-07-31 16:55:10' },
    { from: null, to: 'CREATED', time: '2026-07-31 16:55:02' },
  ],
};

const App = {
  components: { AppSidebar, ShopSelector },
  setup() {
    const activeTab = ref('draft');
    const selectedShopId = ref('');
    const isBranch = TASK.state === 'PUBLISH_REJECTED' || TASK.state === 'PUBLISH_UNKNOWN';
    const currentIndex = isBranch ? MAIN_FLOW.indexOf('PUBLISHING') : MAIN_FLOW.indexOf(TASK.state);

    const steps = MAIN_FLOW.map((state, i) => ({
      state,
      label: STEP_LABEL[state],
      status: i < currentIndex ? 'finish' : (i === currentIndex ? (isBranch ? 'finish' : 'process') : 'wait'),
    }));

    const actionRules = {
      reoptimize: TASK.state === 'DRAFT_READY',
      prepare: TASK.state === 'DRAFT_READY',
      publish: TASK.state === 'READY_FOR_PUBLISH',
    };

    // 「新建任务」提交后会跳转到这里，通过 URL query 的 justCreated=1 触发一次轮询提示条，
    // 模拟真实场景下前端定时 GET /tasks/{id} 直到状态推进到 DRAFT_READY。
    const params = new URLSearchParams(location.search);
    const justCreated = params.get('justCreated') === '1';
    const polling = ref(justCreated && TASK.state !== 'DRAFT_READY');
    let pollTimer = null;
    onMounted(() => {
      if (polling.value) {
        pollTimer = setInterval(() => {}, 3000); // 预览态：仅展示轮询中的视觉反馈，不真正请求
      }
    });
    onUnmounted(() => { if (pollTimer) clearInterval(pollTimer); });
    function stopPollingPreview() { polling.value = false; }

    // 发布确认弹窗：要求手动输入 PUBLISH-{task_id} 才能真正发布
    const publishDialogVisible = ref(false);
    const publishConfirmText = ref('');
    const publishConfirmExpected = `PUBLISH-${TASK.id}`;
    function openPublishDialog() { publishConfirmText.value = ''; publishDialogVisible.value = true; }
    function confirmPublish() {
      if (publishConfirmText.value !== publishConfirmExpected) {
        ElementPlus.ElMessage.error('确认词不匹配，请手动输入完整任务确认词');
        return;
      }
      publishDialogVisible.value = false;
      ElementPlus.ElMessage.success('（预览）已提交发布请求');
    }

    function slotList(prefix, count) {
      return Array.from({ length: count }, (_, i) => `${prefix}${i + 1}`);
    }

    function goImageReview() {
      location.href = 'image-review.html';
    }

    // 智能详情页相关
    const intelligentDetailType = ref('simple'); // simple | intelligent
    const intelligentDetailLoading = ref(false);
    const intelligentDetailEditorVisible = ref(false);
    const intelligentDetailSaved = ref(false);
    const intelligentDetailEditorUrl = ref('');

    function initIntelligentDetail() {
      intelligentDetailLoading.value = true;
      // 预览模式：模拟调用 POST /api/v2/tasks/{task_id}/intelligent-detail/init
      setTimeout(() => {
        intelligentDetailEditorUrl.value = 'https://intelligent-editor.1688.com/editor?recogniseId=demo-12345';
        intelligentDetailEditorVisible.value = true;
        intelligentDetailLoading.value = false;
        ElementPlus.ElMessage.success('智能详情页编辑器已加载');
      }, 800);
    }

    function closeIntelligentDetailEditor() {
      intelligentDetailEditorVisible.value = false;
    }

    // 监听编辑器PostMessage
    function setupIntelligentDetailListener() {
      window.addEventListener('message', (event) => {
        // 预览模式：实际应用中需要验证 event.origin
        if (event.data && event.data.actionName === 'submit') {
          const { pageId, recogniseId, pageContent } = event.data;
          // 预览模式：模拟调用 POST /api/v2/tasks/{task_id}/intelligent-detail/submit
          intelligentDetailLoading.value = true;
          setTimeout(() => {
            intelligentDetailSaved.value = true;
            intelligentDetailEditorVisible.value = false;
            intelligentDetailLoading.value = false;
            ElementPlus.ElMessage.success('智能详情页内容已保存到草稿');
          }, 500);
        }
      });
    }

    onMounted(() => {
      if (polling.value) {
        pollTimer = setInterval(() => {}, 3000);
      }
      setupIntelligentDetailListener();
    });

    return {
      TASK, STATE_META, steps, isBranch, activeTab, actionRules,
      slotList, goImageReview, polling, stopPollingPreview,
      publishDialogVisible, publishConfirmText, publishConfirmExpected, openPublishDialog, confirmPublish,
      intelligentDetailType, intelligentDetailLoading, intelligentDetailEditorVisible,
      intelligentDetailSaved, intelligentDetailEditorUrl,
      initIntelligentDetail, closeIntelligentDetailEditor,
      selectedShopId,
    };
  },
  template: `
    <div class="app-shell">
      <app-sidebar active="task-detail" />
      <div class="main-area">
        <shop-selector v-model="selectedShopId" />
    <div class="container">
      <div class="breadcrumb"><a href="index.html">任务列表</a> / <span class="mono">{{ TASK.id }}</span></div>

      <el-alert v-if="polling" type="info" show-icon :closable="false" style="margin-bottom:18px">
        <template #title>正在自动轮询任务状态…</template>
        任务已提交，三路工作流和草稿组装可能需要数分钟到数十分钟完成，本页会自动刷新。完成后请先审查草稿，不满意可重新优化。
      </el-alert>

      <el-alert v-if="TASK.state === 'DRAFT_READY'" type="warning" show-icon :closable="false" style="margin-bottom:18px">
        <template #title>草稿已就绪，请审查标题、图片、属性、SKU</template>
        <div style="margin-top:8px">
          请仔细查看下方生成的草稿内容。如果发现问题：
          <ul style="margin:8px 0 0 20px;line-height:1.7">
            <li><b>图片不满意</b>：点击下方「进入图片人工审核」，标记问题图片并提交优化请求，系统会重新运行图片工作流并重新组装草稿</li>
            <li><b>标题或属性不满意</b>：可以重新运行对应的工作流，完成后会自动重新组装草稿</li>
            <li><b>草稿满意</b>：点击底部「生成发布参数」按钮，系统会上传图片到1688相册并生成最终发布参数</li>
          </ul>
        </div>
      </el-alert>


      <el-alert v-if="TASK.lastError" type="error" show-icon :closable="false" style="margin-bottom:18px">
        <template #title><b>{{ TASK.lastError }}</b></template>
        远程结果不确定的发布任务不会自动重试，请先在 1688 后台核对商品实际状态，再手动推进为已发布或拒绝重新组装。
      </el-alert>

      <el-card shadow="never" style="margin-bottom:18px">
        <div style="display:flex;align-items:flex-start;justify-content:space-between;gap:20px">
          <div style="display:flex;align-items:center;gap:14px;flex-wrap:wrap">
            <div>
              <div class="head-id">{{ TASK.id }}</div>
              <div class="head-meta">
                <span>revision <b>{{ TASK.revision }}</b></span>
                <span>创建 <b>{{ TASK.created }}</b></span>
                <span>更新 <b>{{ TASK.updated }}</b></span>
              </div>
            </div>
            <el-tag :type="STATE_META[TASK.state].type" effect="light" size="large">
              <el-icon v-if="TASK.state==='PUBLISH_UNKNOWN'" style="margin-right:4px;vertical-align:-2px"><Warning /></el-icon>
              {{ STATE_META[TASK.state].label }}
            </el-tag>
          </div>
          <el-button>刷新状态</el-button>
        </div>
      </el-card>

      <el-card shadow="never" style="margin-bottom:18px">
        <div class="subhead">流水线进度</div>
        <el-steps :active="steps.filter(s=>s.status==='finish').length" finish-status="success" align-center>
          <el-step v-for="s in steps" :key="s.state" :title="s.label" :status="s.status === 'process' ? 'process' : (s.status === 'finish' ? 'success' : 'wait')" />
          <el-step v-if="isBranch" :title="STATE_META[TASK.state].label" :status="TASK.state === 'PUBLISH_UNKNOWN' ? 'error' : 'error'" />
        </el-steps>
      </el-card>

      <el-row :gutter="14" style="margin-bottom:18px">
        <el-col :span="6" v-for="wf in Object.values(TASK.workflows)" :key="wf.label">
          <el-card shadow="never" :body-style="{padding:'16px'}">
            <div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:10px">
              <div class="wf-card-title"><el-icon :size="17" color="var(--accent)"><component :is="wf.icon" /></el-icon>{{ wf.label }}</div>
              <el-tag type="success" size="small">已完成</el-tag>
            </div>
            <div class="wf-row"><span>远程 Run ID</span><b>{{ wf.runId }}</b></div>
            <div class="wf-row"><span>最近刷新</span><b>{{ wf.refreshed }}</b></div>
            <div style="margin-top:10px;text-align:right"><el-button size="small" disabled>刷新结果</el-button></div>
          </el-card>
        </el-col>
        <el-col :span="6">
          <el-card shadow="never" :body-style="{padding:'16px'}">
            <div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:10px">
              <div class="wf-card-title"><el-icon :size="17" color="var(--accent)"><VideoCamera /></el-icon>视频准备</div>
              <el-tag type="success" size="small">已就绪</el-tag>
            </div>
            <div class="wf-row"><span>主图视频</span><b>{{ TASK.draft.videos.main.videoId }}</b></div>
            <div class="wf-row"><span>介绍视频</span><b>{{ TASK.draft.videos.intro.videoId }}</b></div>
            <div style="margin-top:10px;text-align:right"><el-button size="small" disabled>转码状态</el-button></div>
          </el-card>
        </el-col>
      </el-row>

      <el-card shadow="never">
        <el-tabs v-model="activeTab">
          <el-tab-pane label="草稿预览" name="draft">
            <div class="subhead">属性</div>
            <el-table :data="TASK.draft.attributes" size="small">
              <el-table-column prop="name" label="属性名" width="160" />
              <el-table-column prop="value" label="取值" class-name="mono" />
              <el-table-column label="是否必填" width="100">
                <template #default="{row}"><el-tag :type="row.required ? 'danger' : 'info'" size="small" effect="plain">{{ row.required ? '必填' : '选填' }}</el-tag></template>
              </el-table-column>
            </el-table>

            <div class="subhead">SKU</div>
            <el-table :data="TASK.draft.skus" size="small">
              <el-table-column prop="key" label="销售属性组合" class-name="mono" />
              <el-table-column label="价格" width="120"><template #default="{row}"><span class="mono">¥{{ row.price }}</span></template></el-table-column>
              <el-table-column prop="stock" label="库存" width="120" class-name="mono" />
            </el-table>

            <div class="subhead">
              <span>图片 · 按槽位绑定，共 {{ TASK.draft.images.main + TASK.draft.images.detail + TASK.draft.images.sku }} 张</span>
              <span style="display:flex;align-items:center;gap:10px;text-transform:none;letter-spacing:0;font-weight:400">
                <el-tag :type="TASK.draft.imageReview.status === 'NEEDS_REVIEW' ? 'warning' : 'success'" size="small">
                  {{ TASK.draft.imageReview.status === 'NEEDS_REVIEW' ? '待人工审核' : '审核通过' }}
                </el-tag>
                <el-button size="small" type="primary" plain @click="goImageReview">进入图片人工审核</el-button>
              </span>
            </div>
            <div style="display:flex;gap:8px;flex-wrap:wrap">
              <el-tag v-for="s in slotList('主图', TASK.draft.images.main)" :key="s" class="img-slot-tag" size="large">{{ s }}</el-tag>
              <el-tag v-for="s in slotList('详情图', TASK.draft.images.detail)" :key="s" class="img-slot-tag" type="info" size="large">{{ s }}</el-tag>
              <el-tag v-for="s in slotList('SKU图', TASK.draft.images.sku)" :key="s" class="img-slot-tag" type="warning" size="large">{{ s }}</el-tag>
            </div>

            <div class="subhead">视频</div>
            <el-table :data="[
              {type:'主图视频', ...TASK.draft.videos.main},
              {type:'介绍视频', ...TASK.draft.videos.intro},
            ]" size="small">
              <el-table-column prop="type" label="类型" width="120" />
              <el-table-column prop="videoId" label="视频 ID" class-name="mono" />
              <el-table-column prop="source" label="来源文件" class-name="mono" />
              <el-table-column label="转码状态" width="120">
                <template #default><el-tag type="success" size="small">就绪</el-tag></template>
              </el-table-column>
            </el-table>

            <div class="subhead">商品详情页</div>
            <el-radio-group v-model="intelligentDetailType" style="margin-bottom:16px">
              <el-radio label="simple">使用详情图（传统方式）</el-radio>
              <el-radio label="intelligent">使用智能详情页（AI生成）</el-radio>
            </el-radio-group>

            <div v-if="intelligentDetailType === 'simple'" style="padding:12px;background:var(--surface-2);border-radius:6px;font-size:13px;color:var(--fg-muted)">
              <el-icon style="vertical-align:-2px;margin-right:4px"><InfoFilled /></el-icon>
              将使用上方的详情图自动拼接成商品详情页
            </div>

            <div v-if="intelligentDetailType === 'intelligent'">
              <el-alert v-if="intelligentDetailSaved" type="success" :closable="false" style="margin-bottom:12px">
                <template #title>智能详情页内容已保存</template>
                发布商品时将使用智能详情页的HTML内容作为商品详情
              </el-alert>

              <div style="display:flex;gap:10px;margin-bottom:12px">
                <el-button
                  type="primary"
                  :loading="intelligentDetailLoading"
                  @click="initIntelligentDetail"
                  v-if="!intelligentDetailEditorVisible"
                >
                  <el-icon style="margin-right:4px"><Edit /></el-icon>
                  打开智能编辑器
                </el-button>
                <el-button
                  v-if="intelligentDetailEditorVisible"
                  @click="closeIntelligentDetailEditor"
                >
                  关闭编辑器
                </el-button>
              </div>

              <div v-if="intelligentDetailEditorVisible" style="border:1px solid var(--border);border-radius:6px;overflow:hidden">
                <div style="background:var(--surface-2);padding:8px 12px;border-bottom:1px solid var(--border);font-size:12px;color:var(--fg-muted)">
                  <el-icon style="vertical-align:-2px;margin-right:4px"><Link /></el-icon>
                  智能编辑器（1688官方）
                </div>
                <iframe
                  :src="intelligentDetailEditorUrl"
                  style="width:100%;height:600px;border:none;display:block"
                  sandbox="allow-scripts allow-same-origin allow-forms"
                />
              </div>

              <el-alert v-if="!intelligentDetailEditorVisible && !intelligentDetailSaved" type="info" :closable="false">
                <template #title>关于智能详情页</template>
                点击"打开智能编辑器"按钮，将在下方嵌入1688官方的智能详情页编辑器。编辑完成后点击编辑器内的提交按钮，内容会自动保存到草稿中。
              </el-alert>
            </div>
          </el-tab-pane>

          <el-tab-pane label="发布参数与校验" name="payload">
            <div class="subhead">哈希校验</div>
            <div style="display:flex;justify-content:space-between;font-size:12.5px;padding:8px 0;border-bottom:1px solid var(--border)">
              <span>Payload SHA-256</span><b class="mono">{{ TASK.payload.sha256 }}</b>
            </div>
            <div style="display:flex;justify-content:space-between;font-size:12.5px;padding:8px 0">
              <span>运营工作簿 SHA-256</span><b class="mono">{{ TASK.payload.operationsSha }}</b>
            </div>
            <div class="subhead">校验问题</div>
            <el-alert v-for="(iss,i) in TASK.payload.issues" :key="i" :type="iss.severity === 'error' ? 'error' : 'warning'" show-icon :closable="false" style="margin-bottom:8px">
              <template #title>{{ iss.message }}</template>
              <span class="mono" style="font-size:11px">{{ iss.field }}</span>
            </el-alert>
            <div v-if="!TASK.payload.issues.length" style="color:var(--fg-subtle);font-size:13px">无校验问题</div>
          </el-tab-pane>

          <el-tab-pane label="事件日志" name="events">
            <el-timeline>
              <el-timeline-item v-for="(e,i) in TASK.events" :key="i" :timestamp="e.time" placement="top">
                <template v-if="e.from"><b class="mono">{{ e.from }}</b><span class="timeline-arrow">→</span><b class="mono">{{ e.to }}</b></template>
                <template v-else>创建任务，进入 <b class="mono">{{ e.to }}</b></template>
              </el-timeline-item>
            </el-timeline>
          </el-tab-pane>
        </el-tabs>
      </el-card>
    </div>

    <div class="action-bar">
      <div class="action-bar-inner">
        <div class="action-bar-hint">
          <template v-if="TASK.state === 'DRAFT_READY'">
            <el-icon color="var(--s-orange)"><Warning /></el-icon>
            草稿已就绪，请先审查标题、图片、属性。满意后点击「生成发布参数」，不满意则进入图片审核或重新运行对应工作流。
          </template>
          <template v-else-if="TASK.state === 'PUBLISH_UNKNOWN'">
            <el-icon color="var(--s-orange)"><Warning /></el-icon>
            发布结果未知，已禁止自动重试。请人工核对 1688 后台后，再决定标记为已发布或拒绝重新组装。
          </template>
          <template v-else>当前状态「{{ STATE_META[TASK.state].label }}」，操作按钮已按状态机规则启用/禁用</template>
        </div>
        <div style="display:flex;gap:10px">
          <el-button :disabled="!actionRules.reoptimize" @click="goImageReview">重新优化图片</el-button>
          <el-button :disabled="!actionRules.prepare">生成发布参数</el-button>
          <el-button type="primary" :disabled="!actionRules.publish" @click="openPublishDialog">发布</el-button>
        </div>
      </div>
    </div>

    <el-dialog v-model="publishDialogVisible" title="确认发布" width="460px">
      <p style="font-size:13px;color:var(--fg-muted);margin-bottom:14px">
        发布后将调用 1688 正式接口提交商品，为防止误触，请手动输入下方确认词：
      </p>
      <div class="mono" style="background:var(--surface-2);padding:8px 12px;border-radius:6px;margin-bottom:14px;font-size:13px">{{ publishConfirmExpected }}</div>
      <el-input v-model="publishConfirmText" :placeholder="publishConfirmExpected" @keyup.enter="confirmPublish" />
      <template #footer>
        <el-button @click="publishDialogVisible=false">取消</el-button>
        <el-button type="primary" :disabled="publishConfirmText !== publishConfirmExpected" @click="confirmPublish">确认发布</el-button>
      </template>
    </el-dialog>
      </div>
    </div>
  `,
};

const app = createApp(App);
app.use(ElementPlus);
app.component('AppSidebar', AppSidebar);
for (const [key, component] of Object.entries(_iconsLib)) {
  app.component(key, component);
}
app.mount('#app');
