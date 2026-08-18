// 静态预览专用：Vue 3 + Element Plus（CDN），所有数据为示例，不发起网络请求。
// 表单字段对应后端 inputs/{task_id}/workflow.json 的三段结构（title / images / shuxing），
// 目的是让用户填结构化表单而不是手写 JSON。

const { createApp, ref, reactive, computed } = Vue;
const _iconsLib = window.ElementPlusIconsVue;

const PIPELINE_STEPS = [
  { key: 'create', title: '创建任务', detail: '写入任务记录' },
  { key: 'upload', title: '上传输入文件', detail: '图片、视频写入 inputs/ 目录' },
  { key: 'title', title: '百炼标题工作流', detail: '' },
  { key: 'images', title: 'Coze 图片工作流', detail: '' },
  { key: 'attributes', title: '百炼属性工作流', detail: '' },
  { key: 'assemble', title: '组装草稿', detail: '汇合三路结果 + 运营配置' },
];

const App = {
  components: { AppSidebar, ShopSelector },
  setup() {
    const phase = ref('form'); // form | running | done | error
    const selectedShopId = ref('');
    const form = reactive({
      taskId: '',
      // 通用字段
      productName: '',        // 三个工作流都用这个
      // 标题工作流 (title)
      brandName: '',          // brand_name
      currentTitle: '',       // current_title
      taskType: '',           // task_type
      maxResults: 10,         // max_results
      topK: 10,               // top_k
      candidateCount: 3,      // candidate_count
      // 图片工作流 (images)
      parameters: '',         // parameters
      platform: '1688',       // platform
      mainImages: [],
      templateImage: [],      // moban
      detailImages: [],       // detail_image
      // 属性工作流 (shuxing)
      lieu: '',               // lieu: 类目
      // 视频
      mainVideo: [],
      introVideo: [],
    });

    const steps = ref(PIPELINE_STEPS.map(s => ({ ...s, status: 'wait' })));
    const currentStepIndex = ref(-1);

    const canSubmit = computed(() =>
      /^[A-Za-z0-9_-]+$/.test(form.taskId) &&
      form.productName.trim().length > 0 &&
      form.lieu.trim().length > 0 &&
      form.mainImages.length > 0
    );

    function validateTaskId(value) {
      if (!value) return '';
      if (!/^[A-Za-z0-9_-]+$/.test(value)) return '只能包含字母、数字、下划线、短横线';
      return '';
    }
    const taskIdError = computed(() => validateTaskId(form.taskId));

    function handleMainImagesChange(file, fileList) { form.mainImages = fileList; }
    function handleTemplateImageChange(file, fileList) { form.templateImage = fileList.slice(0, 1); }
    function handleDetailImagesChange(file, fileList) { form.detailImages = fileList; }
    function handleMainVideoChange(file, fileList) { form.mainVideo = fileList.slice(0, 1); }
    function handleIntroVideoChange(file, fileList) { form.introVideo = fileList.slice(0, 1); }

    let timer = null;

    function runStep(index) {
      if (index >= steps.value.length) {
        phase.value = 'done';
        return;
      }
      currentStepIndex.value = index;
      steps.value[index].status = 'running';
      const durations = { create: 400, upload: 900, title: 1800, images: 2400, attributes: 2000, assemble: 1200 };
      const key = steps.value[index].key;
      timer = setTimeout(() => {
        steps.value[index].status = 'done';
        steps.value[index].detail = stepDoneDetail(key);
        runStep(index + 1);
      }, durations[key] || 1000);
    }

    function stepDoneDetail(key) {
      const map = {
        create: `任务 ${form.taskId} 已创建`,
        upload: `已写入 ${form.mainImages.length} 张图片` + (form.mainVideo.length || form.introVideo.length ? ' + 视频' : ''),
        title: '已提交，等待远程 Run 完成',
        images: '已提交，等待远程 Run 完成',
        attributes: '已提交，等待远程 Run 完成',
        assemble: '草稿已生成，等待人工审查',
      };
      return map[key] || '完成';
    }

    function submit() {
      if (!canSubmit.value) {
        ElementPlus.ElMessage.warning('请完整填写任务 ID、产品名称、类目，并至少上传 1 张主图');
        return;
      }
      phase.value = 'running';
      runStep(0);
    }

    function goToDraft() {
      location.href = `task.html?id=${form.taskId || 'JOB-2026-0801-005'}&justCreated=1`;
    }

    function cancelAndEdit() {
      clearTimeout(timer);
      phase.value = 'form';
      steps.value = PIPELINE_STEPS.map(s => ({ ...s, status: 'wait' }));
    }

    function handleShopChange(shopId) {
      console.log('店铺切换:', shopId);
      selectedShopId.value = shopId;
    }

    return {
      phase, form, steps, currentStepIndex, canSubmit, taskIdError,
      handleMainImagesChange, handleTemplateImageChange, handleDetailImagesChange, handleMainVideoChange, handleIntroVideoChange,
      submit, goToDraft, cancelAndEdit,
      selectedShopId, handleShopChange,
    };
  },
  template: `
    <div class="app-shell">
      <app-sidebar active="new-task" />
      <div class="main-area">
        <shop-selector v-model="selectedShopId" @change="handleShopChange" />
        <div class="container">
          <div class="breadcrumb"><a href="index.html">任务列表</a> / 新建任务</div>
          <div class="page-title">新建任务</div>
          <div class="page-sub" style="margin-bottom:24px">
            填写产品信息并上传素材，点击「一键生成草稿」后系统会自动创建任务、提交标题/图片/属性三路工作流并等待汇合，全程无需分步操作
          </div>

          <template v-if="phase === 'form'">
            <el-card shadow="never" class="form-card">
              <div class="form-section-title"><el-icon color="var(--accent)"><Tickets /></el-icon>任务标识</div>
              <div class="form-section-hint">全局唯一，仅支持字母、数字、下划线、短横线</div>
              <el-form label-position="top">
                <el-form-item label="任务 ID" :error="taskIdError" required>
                  <el-input v-model="form.taskId" placeholder="例如 JOB-2026-0810-001" />
                </el-form-item>
              </el-form>

              <el-divider />

              <div class="form-section-title"><el-icon color="var(--accent)"><Document /></el-icon>产品信息</div>
              <div class="form-section-hint">对应三路工作流的入参：title、images、shuxing</div>
              <el-form label-position="top">
                <el-row :gutter="16">
                  <el-col :span="12">
                    <el-form-item label="产品名称" required>
                      <el-input v-model="form.productName" placeholder="例如 黑胶贝壳帽" />
                    </el-form-item>
                  </el-col>
                  <el-col :span="12">
                    <el-form-item label="类目" required>
                      <el-input v-model="form.lieu" placeholder="例如 成人帽" />
                    </el-form-item>
                  </el-col>
                </el-row>
                <el-row :gutter="16">
                  <el-col :span="12">
                    <el-form-item label="品牌名称（可选）">
                      <el-input v-model="form.brandName" placeholder="无品牌可留空" />
                    </el-form-item>
                  </el-col>
                  <el-col :span="12">
                    <el-form-item label="当前标题（可选）">
                      <el-input v-model="form.currentTitle" placeholder="如有现有标题，填写后可基于此优化" />
                    </el-form-item>
                  </el-col>
                </el-row>
                <el-row :gutter="16">
                  <el-col :span="12">
                    <el-form-item label="参数/规格（可选，图片生成）">
                      <el-input v-model="form.parameters" placeholder="例如 卡其色,黑色,粉色,藏青色,米色" />
                    </el-form-item>
                  </el-col>
                  <el-col :span="12">
                    <el-form-item label="图片生成平台">
                      <el-select v-model="form.platform" placeholder="选择平台" style="width:100%">
                        <el-option label="1688" value="1688" />
                        <el-option label="淘宝" value="taobao" />
                        <el-option label="天猫" value="tmall" />
                      </el-select>
                    </el-form-item>
                  </el-col>
                </el-row>
                <el-form-item label="任务类型（可选）">
                  <el-input v-model="form.taskType" placeholder="留空使用默认" style="max-width:400px" />
                </el-form-item>
              </el-form>

              <el-divider />

              <div class="form-section-title"><el-icon color="var(--accent)"><Setting /></el-icon>标题生成配置（高级选项）</div>
              <div class="form-section-hint">控制标题生成的数据采集和生成数量，默认值适用于大部分场景</div>
              <el-form label-position="top">
                <el-row :gutter="16">
                  <el-col :span="8">
                    <el-form-item label="同行标题最大采集数">
                      <el-input-number v-model="form.maxResults" :min="1" :max="50" style="width:100%" />
                    </el-form-item>
                  </el-col>
                  <el-col :span="8">
                    <el-form-item label="生意参谋最大采集数">
                      <el-input-number v-model="form.topK" :min="1" :max="50" style="width:100%" />
                    </el-form-item>
                  </el-col>
                  <el-col :span="8">
                    <el-form-item label="最多生成标题数">
                      <el-input-number v-model="form.candidateCount" :min="1" :max="20" style="width:100%" />
                    </el-form-item>
                  </el-col>
                </el-row>
              </el-form>

              <el-divider />

              <div class="form-section-title"><el-icon color="var(--accent)"><Picture /></el-icon>产品图片</div>
              <div class="form-section-hint">主图必填，Coze 图片工作流会以此为基础生成完整的主图、详情图、SKU图组；模板图和详情图可选</div>
              <el-form label-position="top">
                <el-form-item label="产品主图" required>
                  <el-upload drag multiple :auto-upload="false" list-type="picture-card" :file-list="form.mainImages" :on-change="handleMainImagesChange" :on-remove="handleMainImagesChange">
                    <el-icon :size="24"><UploadFilled /></el-icon>
                    <div class="upload-hint">拖拽或点击上传，支持多张</div>
                  </el-upload>
                </el-form-item>
              </el-form>

              <el-divider />

              <div class="form-section-title"><el-icon color="var(--accent)"><PictureFilled /></el-icon>可选图片素材</div>
              <div class="form-section-hint">模板图用于生成参考，详情图用于产品详情页展示</div>
              <el-row :gutter="20">
                <el-col :span="12">
                  <div style="font-size:12.5px;font-weight:500;margin-bottom:8px">模板图（可选，单张）</div>
                  <el-upload drag :auto-upload="false" :limit="1" list-type="picture-card" :file-list="form.templateImage" :on-change="handleTemplateImageChange" :on-remove="handleTemplateImageChange">
                    <el-icon :size="24"><UploadFilled /></el-icon>
                    <div class="upload-hint">作为生成参考的模板图</div>
                  </el-upload>
                </el-col>
                <el-col :span="12">
                  <div style="font-size:12.5px;font-weight:500;margin-bottom:8px">详情图（可选，多张）</div>
                  <el-upload drag multiple :auto-upload="false" list-type="picture-card" :file-list="form.detailImages" :on-change="handleDetailImagesChange" :on-remove="handleDetailImagesChange">
                    <el-icon :size="24"><UploadFilled /></el-icon>
                    <div class="upload-hint">产品详情页图片</div>
                  </el-upload>
                </el-col>
              </el-row>

              <el-divider />

              <div class="form-section-title"><el-icon color="var(--accent)"><VideoCamera /></el-icon>视频（可选）</div>
              <div class="form-section-hint">主图视频和介绍视频将在生成草稿后与图片一起准备，转码完成后随发布参数一并提交</div>
              <el-row :gutter="20">
                <el-col :span="12">
                  <div style="font-size:12.5px;font-weight:500;margin-bottom:8px">主图视频</div>
                  <el-upload drag :auto-upload="false" :limit="1" :file-list="form.mainVideo" :on-change="handleMainVideoChange" :on-remove="handleMainVideoChange" accept="video/*">
                    <el-icon :size="24"><UploadFilled /></el-icon>
                    <div class="upload-hint">mp4/mov/avi，最大 50MB</div>
                  </el-upload>
                </el-col>
                <el-col :span="12">
                  <div style="font-size:12.5px;font-weight:500;margin-bottom:8px">介绍视频</div>
                  <el-upload drag :auto-upload="false" :limit="1" :file-list="form.introVideo" :on-change="handleIntroVideoChange" :on-remove="handleIntroVideoChange" accept="video/*">
                    <el-icon :size="24"><UploadFilled /></el-icon>
                    <div class="upload-hint">mp4/mov/avi，最大 50MB</div>
                  </el-upload>
                </el-col>
              </el-row>
            </el-card>

            <div class="action-bar">
              <div class="action-bar-inner">
                <div class="action-bar-hint">提交后将依次创建任务、上传素材、并行提交三路工作流、等待完成并自动组装草稿</div>
                <el-button type="primary" size="large" :disabled="!canSubmit" @click="submit">
                  <el-icon style="margin-right:6px"><MagicStick /></el-icon>一键生成草稿
                </el-button>
              </div>
            </div>
          </template>

          <template v-else>
            <el-card shadow="never" class="run-progress-card">
              <div style="display:flex;align-items:center;gap:10px;margin-bottom:4px">
                <span class="mono" style="font-size:15px;font-weight:600">{{ form.taskId }}</span>
                <el-tag v-if="phase==='running'" type="primary" size="small">执行中</el-tag>
                <el-tag v-else type="success" size="small">已完成</el-tag>
              </div>
              <div style="font-size:12.5px;color:var(--fg-muted);margin-bottom:20px">
                三路工作流最长可能耗时数十分钟；离开本页不会中断任务，可随时从任务列表回来查看进度
              </div>

              <div v-for="(s, i) in steps" :key="s.key" class="progress-step-row">
                <div class="progress-step-icon" :class="s.status">
                  <el-icon v-if="s.status==='done'"><Check /></el-icon>
                  <el-icon v-else-if="s.status==='running'" class="is-loading"><Loading /></el-icon>
                  <span v-else style="font-size:12px">{{ i + 1 }}</span>
                </div>
                <div class="progress-step-body">
                  <div class="progress-step-title">{{ s.title }}</div>
                  <div class="progress-step-detail">{{ s.detail }}</div>
                </div>
              </div>
            </el-card>

            <div class="action-bar">
              <div class="action-bar-inner">
                <div class="action-bar-hint">
                  <template v-if="phase==='running'">正在自动执行，无需等待可先返回任务列表，完成后状态会自动更新</template>
                  <template v-else>草稿已生成，可以进入任务详情页查看并审核</template>
                </div>
                <div style="display:flex;gap:10px">
                  <el-button v-if="phase==='running'" @click="location.href='index.html'">返回任务列表</el-button>
                  <el-button v-else @click="cancelAndEdit">重新填写</el-button>
                  <el-button type="primary" :disabled="phase!=='done'" @click="goToDraft">
                    查看生成的草稿
                  </el-button>
                </div>
              </div>
            </div>
          </template>
        </div>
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
