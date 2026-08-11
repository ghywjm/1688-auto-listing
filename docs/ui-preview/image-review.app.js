// 真实 API 调用专用：Vue 3 + Element Plus（CDN）
// 图片槽位命名严格遵循后端 image_urls_id 契约（主图N / 详情图N / SKU图N），
// 精准替换的关键 —— 优化请求和回填都按槽位名匹配，不依赖数组下标或URL。

const { createApp, ref, reactive, computed } = Vue;
const _iconsLib = window.ElementPlusIconsVue;

// API 配置
const API_BASE = 'http://127.0.0.1:4060/api/v2';
const API_KEY = '147258';
// 从 URL 获取任务 ID
const urlParams = new URLSearchParams(window.location.search);
const TASK_ID = urlParams.get('id') || 'TEST-ATTR-01';

const REASON_TAGS = ['模特/姿势不自然', '背景杂乱', '色差/偏色', '构图裁切问题', '风格与其他图不统一', '细节模糊', '文字水印遮挡', '其它'];

function buildSlots(prefix, count) {
  return Array.from({ length: count }, (_, i) => ({ slot: `${prefix}${i + 1}` }));
}

const GROUPS = [
  { key: 'main', title: '主图', hint: '商品主图轮播，1688 展示区顶部', slots: buildSlots('主图', 5) },
  { key: 'detail', title: '详情图', hint: '详情页正文长图，按顺序拼接', slots: buildSlots('详情图', 8) },
  { key: 'sku', title: 'SKU 图', hint: '销售属性（颜色）对应的选择缩略图', slots: buildSlots('SKU图', 3) },
];

const App = {
  components: { AppSidebar },
  setup() {
    const flags = reactive({}); // { [slot]: { tags: [], text: '', referenceUrls: [] } }
    const uploading = ref(false);

    const dialogVisible = ref(false);
    const activeSlot = ref('');
    const dialogTags = ref([]);
    const dialogText = ref('');
    const dialogFileList = ref([]);

    const totalSlots = computed(() => GROUPS.reduce((n, g) => n + g.slots.length, 0));
    const flaggedCount = computed(() => Object.keys(flags).length);
    const okCount = computed(() => totalSlots.value - flaggedCount.value);

    function isFlagged(slot) {
      return !!flags[slot];
    }

    function openDialog(slot) {
      activeSlot.value = slot;
      const existing = flags[slot];
      dialogTags.value = existing ? [...existing.tags] : [];
      dialogText.value = existing ? existing.text : '';
      dialogFileList.value = [];
      dialogVisible.value = true;
    }

    function closeDialog() {
      dialogVisible.value = false;
    }

    async function saveFlag() {
      if (dialogTags.value.length === 0) {
        ElementPlus.ElMessage.warning('请至少选择一个不合格原因');
        return;
      }

      // 上传参考图到服务器
      uploading.value = true;
      const referenceUrls = [];

      try {
        for (const file of dialogFileList.value) {
          const formData = new FormData();
          formData.append('file', file.raw);

          const response = await fetch(`${API_BASE}/tasks/${TASK_ID}/images/upload-reference`, {
            method: 'POST',
            headers: { 'X-API-Key': API_KEY },
            body: formData
          });

          if (!response.ok) {
            throw new Error('上传失败');
          }

          const data = await response.json();
          referenceUrls.push(data.url);
        }

        // 保存标记（包含实际的URL）
        flags[activeSlot.value] = {
          tags: [...dialogTags.value],
          text: dialogText.value.trim(),
          referenceUrls: referenceUrls,
        };

        dialogVisible.value = false;
        ElementPlus.ElMessage.success(`已标记 ${activeSlot.value} 待优化（${referenceUrls.length} 张参考图）`);
      } catch (error) {
        ElementPlus.ElMessage.error(`参考图上传失败: ${error.message}`);
      } finally {
        uploading.value = false;
      }
    }

    function unflag() {
      delete flags[activeSlot.value];
      dialogVisible.value = false;
      ElementPlus.ElMessage.info(`已取消 ${activeSlot.value} 的标记`);
    }

    function handleFileChange(file, fileList) {
      dialogFileList.value = fileList.slice(0, 3);
    }

    async function approve() {
      try {
        const response = await fetch(`${API_BASE}/tasks/${TASK_ID}/images/approve`, {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
            'X-API-Key': API_KEY
          }
        });

        if (response.ok) {
          ElementPlus.ElMessageBox.alert(
            '审核通过！任务将按当前图片直接推进到「资产准备」阶段。',
            '审核通过',
            {
              confirmButtonText: '返回任务详情',
              callback: () => {
                window.location.href = `task.html?id=${TASK_ID}`;
              }
            }
          );
        } else {
          const error = await response.json();
          ElementPlus.ElMessage.error(`审核通过失败: ${error.detail || '未知错误'}`);
        }
      } catch (error) {
        ElementPlus.ElMessage.error(`网络错误: ${error.message}`);
      }
    }

    async function submitOptimize() {
      if (flaggedCount.value === 0) {
        ElementPlus.ElMessage.warning('请先标记至少一个需要优化的图片');
        return;
      }

      const targets = Object.entries(flags).map(([slot, f]) => ({
        slot,
        reason_tags: f.tags,
        reason_text: f.text,
        reference_images: f.referenceUrls,
      }));

      try {
        const response = await fetch(`${API_BASE}/tasks/${TASK_ID}/images/optimize`, {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
            'X-API-Key': API_KEY
          },
          body: JSON.stringify({ targets })
        });

        if (response.ok) {
          ElementPlus.ElMessageBox.alert(
            `已提交 ${targets.length} 个图片的优化请求。<br><br>
            <b>预计时间：4-5 分钟</b><br><br>
            Coze 工作流仅重新生成被标记的槽位，其余图片保持不变。
            完成后刷新页面查看优化结果。`,
            '优化请求已提交',
            {
              confirmButtonText: '知道了',
              dangerouslyUseHTMLString: true,
              callback: () => {
                // 可选：5分钟后提示用户刷新
                setTimeout(() => {
                  ElementPlus.ElNotification({
                    title: '优化可能已完成',
                    message: '请刷新页面查看优化后的图片',
                    type: 'info',
                    duration: 0
                  });
                }, 5 * 60 * 1000);
              }
            }
          );
        } else {
          const error = await response.json();
          ElementPlus.ElMessage.error(`提交失败: ${error.detail || '未知错误'}`);
        }
      } catch (error) {
        ElementPlus.ElMessage.error(`网络错误: ${error.message}`);
      }
    }

    return {
      GROUPS, REASON_TAGS, flags, uploading,
      dialogVisible, activeSlot, dialogTags, dialogText, dialogFileList,
      totalSlots, flaggedCount, okCount,
      isFlagged, openDialog, closeDialog, saveFlag, unflag, handleFileChange,
      approve, submitOptimize,
    };
  },
  template: `
    <div class="app-shell">
      <app-sidebar active="image-review" />
      <div class="main-area">
    <div class="container">
      <div class="breadcrumb">
        <a href="index.html">任务列表</a> / <a href="task.html?id=${TASK_ID}">${TASK_ID}</a> / 图片人工审核
      </div>

      <div style="display:flex;align-items:flex-start;justify-content:space-between;gap:20px;margin-bottom:18px">
        <div>
          <div class="page-title">图片人工审核</div>
          <div class="page-sub">按槽位标注需要重做的图片，附带原因和参考图，Coze 工作流将只重新生成这些槽位</div>
        </div>
        <el-button @click="location.href='task.html?id=${TASK_ID}'">返回任务详情</el-button>
      </div>

      <el-alert type="info" :closable="false" show-icon style="margin-bottom:20px" class="ap-alert">
        <template #title>
          <b>这批图片来自首轮 Coze 生图工作流，当前处于「人工审核」停留点</b>
        </template>
        标记不合格的图片并提交后，任务转入「图片优化」链路：Coze 工作流只重新生成被标记的槽位，其余图片原样保留。
        系统按<b>槽位名</b>（如「主图2」「详情图7」）精准匹配替换，不依赖图片顺序或 URL。
      </el-alert>

      <el-row :gutter="14" style="margin-bottom:20px">
        <el-col :span="8">
          <el-card shadow="never" :body-style="{padding:'14px 16px'}">
            <div style="font-size:11.5px;color:var(--fg-muted);text-transform:uppercase;letter-spacing:.04em">图片总数</div>
            <div style="font-family:var(--font-mono);font-size:22px;font-weight:600;margin-top:6px">{{ totalSlots }}</div>
          </el-card>
        </el-col>
        <el-col :span="8">
          <el-card shadow="never" :body-style="{padding:'14px 16px'}">
            <div style="font-size:11.5px;color:var(--fg-muted);text-transform:uppercase;letter-spacing:.04em">已标记待优化</div>
            <div style="font-family:var(--font-mono);font-size:22px;font-weight:600;margin-top:6px;color:var(--s-orange)">{{ flaggedCount }}</div>
          </el-card>
        </el-col>
        <el-col :span="8">
          <el-card shadow="never" :body-style="{padding:'14px 16px'}">
            <div style="font-size:11.5px;color:var(--fg-muted);text-transform:uppercase;letter-spacing:.04em">通过</div>
            <div style="font-family:var(--font-mono);font-size:22px;font-weight:600;margin-top:6px;color:var(--s-green)">{{ okCount }}</div>
          </el-card>
        </el-col>
      </el-row>

      <div v-for="g in GROUPS" :key="g.key" style="margin-bottom:28px">
        <div class="group-title-row">
          <span class="name">{{ g.title }}</span>
          <span class="hint">{{ g.slots.length }} 张 · {{ g.hint }}</span>
        </div>
        <el-row :gutter="14">
          <el-col :span="4" v-for="s in g.slots" :key="s.slot" style="margin-bottom:14px">
            <el-card shadow="hover" :body-style="{padding:'0'}" :style="isFlagged(s.slot) ? {borderColor:'#FDBA74', boxShadow:'0 0 0 1px #FDBA74'} : {}">
              <div class="photo-thumb">
                <el-icon :size="28" class="ph-icon"><Picture /></el-icon>
                <el-tag size="small" class="slot-chip" style="position:absolute;top:6px;left:6px;background:rgba(15,23,42,.72);color:#fff;border:none">{{ s.slot }}</el-tag>
                <el-tag v-if="isFlagged(s.slot)" size="small" type="warning" effect="dark" style="position:absolute;top:6px;right:6px">待优化</el-tag>
              </div>
              <div style="padding:10px 10px 12px">
                <el-button size="small" :type="isFlagged(s.slot) ? 'warning' : 'default'" :plain="!isFlagged(s.slot)" style="width:100%" @click="openDialog(s.slot)">
                  <el-icon style="margin-right:4px"><component :is="isFlagged(s.slot) ? 'EditPen' : 'Warning'" /></el-icon>
                  {{ isFlagged(s.slot) ? '修改标记' : '标记为不合格' }}
                </el-button>
                <div v-if="isFlagged(s.slot)" class="reason-preview">
                  <el-tag v-for="t in flags[s.slot].tags" :key="t" size="small" type="warning" style="margin:0 4px 4px 0">{{ t }}</el-tag>
                  <div v-if="flags[s.slot].text" style="margin-top:4px;color:var(--fg-muted)">{{ flags[s.slot].text }}</div>
                  <div v-if="flags[s.slot].refCount" style="margin-top:4px;color:var(--fg-subtle)">参考图 × {{ flags[s.slot].refCount }}</div>
                </div>
              </div>
            </el-card>
          </el-col>
        </el-row>
      </div>
    </div>

    <el-dialog v-model="dialogVisible" width="520px" :show-close="true">
      <template #header>
        <div style="display:flex;align-items:center;gap:8px;font-size:15px;font-weight:600">
          标记待优化 <el-tag size="small" class="slot-chip">{{ activeSlot }}</el-tag>
        </div>
      </template>

      <div style="margin-bottom:18px">
        <div style="font-size:12.5px;font-weight:600;color:var(--fg-muted);margin-bottom:8px">不合格原因（可多选）</div>
        <el-checkbox-group v-model="dialogTags">
          <el-checkbox-button v-for="t in REASON_TAGS" :key="t" :label="t">{{ t }}</el-checkbox-button>
        </el-checkbox-group>
      </div>

      <div style="margin-bottom:18px">
        <div style="font-size:12.5px;font-weight:600;color:var(--fg-muted);margin-bottom:8px">补充说明</div>
        <el-input v-model="dialogText" type="textarea" :rows="3" placeholder="例如：模特手部姿势不自然，背景与主图风格不统一" />
      </div>

      <div>
        <div style="font-size:12.5px;font-weight:600;color:var(--fg-muted);margin-bottom:8px">参考图（告诉融合工作流希望改成什么样）</div>
        <el-upload
          drag multiple :auto-upload="false" list-type="picture-card"
          :limit="3" :file-list="dialogFileList" :on-change="handleFileChange" :on-remove="handleFileChange">
          <el-icon :size="26"><UploadFilled /></el-icon>
          <div class="ref-drop-text">拖拽图片到此处，或 <b>点击选择文件</b></div>
        </el-upload>
        <div style="font-size:11.5px;color:var(--fg-subtle);margin-top:6px">支持 jpg/png，最多 3 张。参考图和原因说明会一并传给融合工作流作为该槽位的重绘依据。</div>
      </div>

      <template #footer>
        <div style="display:flex;justify-content:space-between">
          <el-button v-if="isFlagged(activeSlot)" type="danger" plain @click="unflag">取消标记</el-button>
          <div v-else></div>
          <div>
            <el-button @click="closeDialog">取消</el-button>
            <el-button type="primary" @click="saveFlag">保存标记</el-button>
          </div>
        </div>
      </template>
    </el-dialog>

    <div class="action-bar">
      <div class="action-bar-inner">
        <div class="action-bar-hint">
          <template v-if="flaggedCount === 0">尚未标记任何图片 — 可直接「审核通过，进入下一步」</template>
          <template v-else>已标记 <b style="color:var(--s-orange);font-family:var(--font-mono)">{{ flaggedCount }}</b> 张图片待优化，提交后将走优化链路（仅重新生成这些槽位）</template>
        </div>
        <div>
          <el-button v-if="flaggedCount === 0" type="primary" @click="approve">审核通过，进入下一步</el-button>
          <el-button v-else type="warning" @click="submitOptimize">提交优化请求（{{ flaggedCount }}）</el-button>
        </div>
      </div>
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
