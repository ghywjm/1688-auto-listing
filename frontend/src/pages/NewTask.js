// 新建任务页逻辑
// 表单填写 + 文件上传 + 调用后端 API 创建任务

const { createApp, ref, reactive, computed, onMounted } = Vue;

const PIPELINE_STEPS = [
  { key: 'snapshot', title: '保存不可变输入', detail: '参数、图片和双视频形成一次快照' },
  { key: 'workflows', title: '后端接管全流程', detail: '工作流、转码、发布均由后端续跑' },
];

const VIDEO_MAX_BYTES = 50 * 1024 * 1024;
const VIDEO_EXTENSIONS = new Set(['mp4', 'mov', 'avi']);

function createNewTaskApp() {
  return {
    components: { AppSidebar: window.AppSidebar },
    setup() {
      const phase = ref('form'); // form | running | done | error
      const errorMessage = ref('');
      const shops = ref([]);
      const shopsLoading = ref(false);

      const form = reactive({
        taskId: '',
        shopId: '',
        // 通用字段
        productName: '',
        // 标题工作流
        taskType: 'optimize',
        maxResults: 10,
        topK: 10,
        candidateCount: 3,
        // 图片工作流
        parameters: '',
        platform: '1688',
        skuImages: [],
        templateImage: [],
        detailImages: [],
        // 其他工作流
        mainImages: [],
        // 属性工作流
        lieu: '',
        // 视频
        mainVideo: [],
        introVideo: [],
        // 相册配置
        albumName: '1688自动上架',
        autoPublish: true,
      });

      const steps = ref(PIPELINE_STEPS.map(s => ({ ...s, status: 'wait' })));
      const currentStepIndex = ref(-1);

      const canSubmit = computed(() =>
        /^[A-Za-z0-9_-]+$/.test(form.taskId) &&
        form.shopId.length > 0 &&
        form.productName.trim().length > 0 &&
        form.lieu.trim().length > 0 &&
        form.parameters.trim().length > 0 &&
        form.skuImages.length > 0 &&
        form.mainImages.length > 0
      );

      function validateTaskId(value) {
        if (!value) return '';
        if (!/^[A-Za-z0-9_-]+$/.test(value)) return '只能包含字母、数字、下划线、短横线';
        return '';
      }

      const taskIdError = computed(() => validateTaskId(form.taskId));

      async function loadShops() {
        shopsLoading.value = true;
        try {
          const result = await window.API.listShops({ activeOnly: true });
          shops.value = (result.shops || []).filter(shop => (
            shop.authorization_status !== 'reauthorization_required'
            && shop.authorization_status !== 'disabled'
          ));
          if (!form.shopId && shops.value.length === 1) {
            form.shopId = shops.value[0].shop_id;
          }
        } catch (error) {
          ElementPlus.ElMessage.error(`加载店铺失败：${error.message}`);
        } finally {
          shopsLoading.value = false;
        }
      }

      onMounted(loadShops);

      // 文件上传处理
      // 用独立 Map 存 blob URL，避免 el-upload 内部只读 url 字段失效
      const _blobUrls = new Map();
      function ensureUrl(fileList) {
        return fileList.map(f => {
          if (!_blobUrls.has(f.uid) && f.raw) {
            _blobUrls.set(f.uid, URL.createObjectURL(f.raw));
          }
          return { ...f, url: _blobUrls.get(f.uid) || f.url };
        });
      }
      function handleSkuImagesChange(file, fileList) {
        form.skuImages = ensureUrl(fileList);
      }
      function handleMainImagesChange(file, fileList) {
        form.mainImages = ensureUrl(fileList);
      }
      function handleTemplateImageChange(file, fileList) {
        form.templateImage = ensureUrl(fileList.slice(0, 1));
      }
      function handleDetailImagesChange(file, fileList) {
        form.detailImages = ensureUrl(fileList);
      }
      function validVideo(file, label) {
        const raw = file.raw || file;
        const extension = (file.name || raw.name || '').split('.').pop().toLowerCase();
        if (!VIDEO_EXTENSIONS.has(extension)) {
          ElementPlus.ElMessage.error(`${label}仅支持 MP4、MOV 或 AVI`);
          return false;
        }
        if (raw.size > VIDEO_MAX_BYTES) {
          ElementPlus.ElMessage.error(`${label}不能超过 50 MiB`);
          return false;
        }
        return true;
      }

      function handleMainVideoChange(file, fileList) {
        form.mainVideo = validVideo(file, '主视频') ? fileList.slice(-1) : [];
      }
      function handleIntroVideoChange(file, fileList) {
        form.introVideo = validVideo(file, '介绍视频') ? fileList.slice(-1) : [];
      }

      // 提交表单
      async function submit() {
        if (!canSubmit.value) {
          ElementPlus.ElMessage.warning('请选择店铺，完整填写任务信息并上传必需素材');
          return;
        }

        phase.value = 'running';
        currentStepIndex.value = 0;
        steps.value[0].status = 'running';

        try {
          const workflowJson = {
            title: {
              product_info: form.productName,
              current_title: '',
              task_type: form.taskType,
              max_results: form.maxResults,
              top_k: form.topK,
              candidate_count: form.candidateCount,
              brand_name: ''
            },
            images: {
              parameters: form.parameters,
              platform: form.platform,
              Product_Name: form.productName
            },
            shuxing: {
              lieu: form.lieu,
              product_name: form.productName
            }
          };

          const snapshotResult = await window.API.putTaskInputSnapshot({
            taskId: form.taskId,
            shopId: form.shopId,
            albumName: form.albumName,
            autoPublish: form.autoPublish,
            skuImages: form.skuImages,
            mobanImage: form.templateImage,
            detailImages: form.detailImages,
            mainImages: form.mainImages,
            mainVideo: form.mainVideo,
            introVideo: form.introVideo,
            workflowJson
          });

          const fileCount = (snapshotResult.counts?.sku || 0) +
                           (snapshotResult.counts?.main || 0) +
                           (snapshotResult.counts?.detail_image || 0) +
                           (snapshotResult.counts?.moban || 0);
          const videoCount = (snapshotResult.counts?.main_video || 0) +
                             (snapshotResult.counts?.intro_video || 0);
          steps.value[0].status = 'done';
          steps.value[0].detail = `${snapshotResult.created ? '已创建' : '已恢复'}快照：${fileCount} 张图片，${videoCount} 个视频`;

          // 步骤 2: 后端协调器从已持久化快照接管后续流程。
          currentStepIndex.value = 1;
          steps.value[1].status = 'done';
          steps.value[1].detail = form.autoPublish
            ? '已启动后端全自动执行，将持续到商品发布完成'
            : '已启动后端执行，发布参数就绪后等待人工确认';

          // 完成
          phase.value = 'done';
          goToTask();

        } catch (error) {
          phase.value = 'error';
          errorMessage.value = error.message;
          if (currentStepIndex.value >= 0) {
            steps.value[currentStepIndex.value].status = 'error';
          }
        }
      }

      function goToTask() {
        window.__APP_ROUTER__.push({ name: 'task', params: { taskId: form.taskId } });
      }

      function goToTasks() {
        window.__APP_ROUTER__.push({ name: 'tasks' });
      }

      function resetToForm() {
        // 只重置状态，保留表单数据
        phase.value = 'form';
        steps.value = PIPELINE_STEPS.map(s => ({ ...s, status: 'wait' }));
        currentStepIndex.value = -1;
        errorMessage.value = '';
      }

      function reset() {
        // 清空所有数据
        phase.value = 'form';
        Object.assign(form, {
          taskId: '',
          shopId: '',
          productName: '',
          taskType: 'optimize',
          maxResults: 10,
          topK: 10,
          candidateCount: 3,
          parameters: '',
          platform: '1688',
          skuImages: [],
          templateImage: [],
          detailImages: [],
          mainImages: [],
          lieu: '',
          mainVideo: [],
          introVideo: [],
          albumName: '1688自动上架',
          autoPublish: true,
        });
        steps.value = PIPELINE_STEPS.map(s => ({ ...s, status: 'wait' }));
        currentStepIndex.value = -1;
        errorMessage.value = '';
      }

      return {
        phase,
        form,
        shops,
        shopsLoading,
        steps,
        currentStepIndex,
        canSubmit,
        taskIdError,
        errorMessage,
        handleSkuImagesChange,
        handleMainImagesChange,
        handleTemplateImageChange,
        handleDetailImagesChange,
        handleMainVideoChange,
        handleIntroVideoChange,
        submit,
        goToTask,
        goToTasks,
        reset,
        resetToForm,
        loadShops,
      };
    },
    template: `
      <div class="app-shell">
        <app-sidebar active="new-task" />
        <div class="main-area">
          <div class="container">
            <div class="breadcrumb"><a href="#/tasks" @click.prevent="goToTasks">任务列表</a> / 新建任务</div>
            <div class="page-title">新建任务</div>
            <div class="page-sub" style="margin-bottom:24px">
              填写产品信息并上传素材，点击「一键创建」后系统会自动创建任务、准备上下文、启动三路工作流
            </div>

            <!-- 表单 -->
            <template v-if="phase === 'form'">
              <el-card shadow="never" style="margin-bottom:16px">
                <template #header><strong>任务标识</strong></template>
                <div style="color:var(--fg-muted);font-size:13px;margin-bottom:12px">
                  全局唯一，仅支持字母、数字、下划线、短横线
                </div>
                <el-form label-position="top">
                  <el-form-item label="任务 ID" :error="taskIdError" required>
                    <el-input v-model="form.taskId" placeholder="例如 TEST-001" style="max-width:400px" />
                  </el-form-item>
                  <el-form-item label="选择店铺" required>
                    <el-select
                      v-model="form.shopId"
                      placeholder="请选择本任务要发布的店铺"
                      :loading="shopsLoading"
                      style="max-width:400px;width:100%">
                      <el-option
                        v-for="shop in shops"
                        :key="shop.shop_id"
                        :label="shop.shop_name + ' (' + shop.shop_id + ')'"
                        :value="shop.shop_id" />
                    </el-select>
                    <div v-if="!shopsLoading && shops.length === 0" style="margin-top:8px;color:var(--s-red);font-size:13px">
                      没有可用店铺，请先前往<a href="#/shops">店铺管理</a>导入长效令牌。
                    </div>
                  </el-form-item>
                </el-form>
              </el-card>

              <el-card shadow="never" style="margin-bottom:16px">
                <template #header><strong>产品信息</strong></template>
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
                      <el-form-item label="SKU 颜色" required>
                        <el-input v-model="form.parameters" placeholder="多个颜色用逗号分隔，如 卡其色,黑色,粉色" />
                      </el-form-item>
                    </el-col>
                    <el-col :span="12">
                      <el-form-item label="平台">
                        <el-input v-model="form.platform" placeholder="例如 1688" />
                      </el-form-item>
                    </el-col>
                  </el-row>
                  <el-row :gutter="16">
                    <el-col :span="12">
                      <el-form-item label="1688相册名称">
                        <el-input v-model="form.albumName" placeholder="图片将上传到该授权店铺中的相册" />
                        <div style="color:var(--fg-muted);font-size:12px;margin-top:4px">
                          图片将上传到该授权店铺中同名相册；不存在时会在点击"准备发布参数"后创建
                        </div>
                      </el-form-item>
                    </el-col>
                  </el-row>
                </el-form>
              </el-card>

              <el-card shadow="never" style="margin-bottom:16px">
                <template #header><strong>标题生成参数</strong></template>
                <el-form label-position="top">
                  <el-row :gutter="16">
                    <el-col :span="8">
                      <el-form-item label="同行最大采集数">
                        <el-input-number v-model="form.maxResults" :min="1" :max="50" style="width:100%" />
                      </el-form-item>
                    </el-col>
                    <el-col :span="8">
                      <el-form-item label="生意参谋最大采集数">
                        <el-input-number v-model="form.topK" :min="1" :max="50" style="width:100%" />
                      </el-form-item>
                    </el-col>
                    <el-col :span="8">
                      <el-form-item label="生成标题数量">
                        <el-input-number v-model="form.candidateCount" :min="1" :max="10" style="width:100%" />
                      </el-form-item>
                    </el-col>
                  </el-row>
                </el-form>
              </el-card>

              <el-card shadow="never" style="margin-bottom:16px">
                <template #header><strong>图片素材</strong></template>
                <el-form label-position="top">
                  <el-form-item label="SKU图" required>
                    <el-upload
                      :file-list="form.skuImages"
                      :on-change="handleSkuImagesChange"
                      :auto-upload="false"
                      list-type="picture-card"
                      multiple
                      accept="image/*">
                      <el-icon><Plus /></el-icon>
                    </el-upload>
                  </el-form-item>

                  <el-form-item label="细节图">
                    <el-upload
                      :file-list="form.detailImages"
                      :on-change="handleDetailImagesChange"
                      :auto-upload="false"
                      list-type="picture-card"
                      multiple
                      accept="image/*">
                      <el-icon><Plus /></el-icon>
                    </el-upload>
                  </el-form-item>

                  <el-form-item label="模板图（可选）">
                    <el-upload
                      :file-list="form.templateImage"
                      :on-change="handleTemplateImageChange"
                      :auto-upload="false"
                      list-type="picture-card"
                      :limit="1"
                      accept="image/*">
                      <el-icon><Plus /></el-icon>
                    </el-upload>
                  </el-form-item>

                  <el-form-item label="主图" required>
                    <el-upload
                      :file-list="form.mainImages"
                      :on-change="handleMainImagesChange"
                      :auto-upload="false"
                      list-type="picture-card"
                      multiple
                      accept="image/*">
                      <el-icon><Plus /></el-icon>
                    </el-upload>
                  </el-form-item>
                </el-form>
              </el-card>

              <el-card shadow="never" style="margin-bottom:16px">
                <template #header><strong>视频素材（可选）</strong></template>
                <el-form label-position="top">
                  <el-form-item label="主视频">
                    <el-upload
                      :file-list="form.mainVideo"
                      :on-change="handleMainVideoChange"
                      :auto-upload="false"
                      :limit="1"
                      accept=".mp4,.mov,.avi">
                      <el-button size="small"><el-icon><Upload /></el-icon>选择文件</el-button>
                    </el-upload>
                  </el-form-item>

                  <el-form-item label="介绍视频">
                    <el-upload
                      :file-list="form.introVideo"
                      :on-change="handleIntroVideoChange"
                      :auto-upload="false"
                      :limit="1"
                      accept=".mp4,.mov,.avi">
                      <el-button size="small"><el-icon><Upload /></el-icon>选择文件</el-button>
                    </el-upload>
                  </el-form-item>
                </el-form>
              </el-card>
            </template>

            <!-- 执行中 -->
            <template v-if="phase === 'running'">
              <el-card shadow="never">
                <el-steps :active="currentStepIndex" direction="vertical">
                  <el-step v-for="(step, index) in steps" :key="step.key"
                           :title="step.title"
                           :description="step.detail"
                           :status="step.status === 'running' ? 'process' :
                                   step.status === 'done' ? 'success' :
                                   step.status === 'error' ? 'error' : 'wait'" />
                </el-steps>
              </el-card>
            </template>

            <!-- 完成 -->
            <template v-if="phase === 'done'">
              <el-result icon="success" title="任务创建成功" sub-title="三路工作流已启动，请前往任务详情页查看进度">
                <template #extra>
                  <el-button type="primary" @click="goToTask">查看任务详情</el-button>
                  <el-button @click="reset">继续创建</el-button>
                </template>
              </el-result>
            </template>

            <!-- 错误 -->
            <template v-if="phase === 'error'">
              <el-result icon="error" title="创建失败" :sub-title="errorMessage">
                <template #extra>
                  <el-button type="primary" @click="resetToForm">返回编辑</el-button>
                </template>
              </el-result>
            </template>

            <!-- 底部操作栏 -->
            <div class="action-bar new-task-action-bar" v-if="phase === 'form'">
              <div class="action-bar-inner">
                <div class="action-bar-hint">
                  <el-icon><InfoFilled /></el-icon>
                  必填项：店铺、任务 ID、产品名称、类目、SKU 颜色、至少 1 张 SKU 图和 1 张主图
                </div>
                <div class="new-task-submit-actions">
                  <div class="new-task-publish-mode">
                    <el-switch
                      v-model="form.autoPublish"
                      inline-prompt
                      active-text="自动发布"
                      inactive-text="人工确认"
                      style="--el-switch-on-color:var(--s-green)" />
                    <span class="new-task-publish-copy">
                      {{ form.autoPublish ? '创建后自动执行并正式发布' : '发布前等待人工确认' }}
                    </span>
                  </div>
                  <div class="new-task-submit-buttons">
                    <el-button @click="goToTasks">取消</el-button>
                    <el-button type="primary" @click="submit" :disabled="!canSubmit">
                      <el-icon style="margin-right:5px"><Check /></el-icon>一键创建
                    </el-button>
                  </div>
                </div>
              </div>
            </div>
          </div>
        </div>
      </div>
    `,
  };
}

// 导出供 HTML 使用
window.createNewTaskApp = createNewTaskApp;
