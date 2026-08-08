// 静态预览专用：Vue 3 + Element Plus（CDN），所有数据为示例，不发起网络请求。
// 图片槽位命名严格遵循后端 image_urls_id 契约（主图N / 详情图N / SKU图N），
// 精准替换的关键 —— 优化请求和回填都按槽位名匹配，不依赖数组下标或URL。

const { createApp, ref, reactive, computed } = Vue;
const _iconsLib = window.ElementPlusIconsVue;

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
    const flags = reactive({}); // { [slot]: { tags: [], text: '', refCount: 0 } }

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

    function saveFlag() {
      if (dialogTags.value.length === 0) {
        ElementPlus.ElMessage.warning('请至少选择一个不合格原因');
        return;
      }
      flags[activeSlot.value] = {
        tags: [...dialogTags.value],
        text: dialogText.value.trim(),
        refCount: dialogFileList.value.length,
      };
      dialogVisible.value = false;
      ElementPlus.ElMessage.success(`已标记 ${activeSlot.value} 待优化`);
    }

    function unflag() {
      delete flags[activeSlot.value];
      dialogVisible.value = false;
      ElementPlus.ElMessage.info(`已取消 ${activeSlot.value} 的标记`);
    }

    function handleFileChange(file, fileList) {
      dialogFileList.value = fileList.slice(0, 3);
    }

    function approve() {
      ElementPlus.ElMessageBox.alert(
        '任务将按当前图片直接推进到「资产准备」阶段（上传相册 → 视频转码检查 → 生成发布参数）。',
        '审核通过（预览）',
        { confirmButtonText: '知道了' }
      );
    }

    function submitOptimize() {
      const targets = Object.entries(flags).map(([slot, f]) => ({
        slot, reason_tags: f.tags, reason_text: f.text, reference_image_count: f.refCount,
      }));
      const payload = { job_id: 'JOB-2026-0801-005', targets };
      ElementPlus.ElMessageBox.alert(
        `<div style="font-family:var(--font-mono);font-size:12px;white-space:pre-wrap;background:#F1F5F9;padding:12px;border-radius:6px;max-height:320px;overflow:auto">${
          JSON.stringify(payload, null, 2).replace(/</g, '&lt;')
        }</div><div style="margin-top:12px;font-size:13px;color:#64748B">融合工作流仅重新生成以上槽位，其余图片保持不变；返回结果按槽位名回填草稿，其它槽位不受影响。</div>`,
        `提交优化请求（预览） — 共 ${targets.length} 项`,
        { confirmButtonText: '知道了', dangerouslyUseHTMLString: true }
      );
    }

    return {
      GROUPS, REASON_TAGS, flags,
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
        <a href="index.html">任务列表</a> / <a href="task.html?id=JOB-2026-0801-005">JOB-2026-0801-005</a> / 图片人工审核
      </div>

      <div style="display:flex;align-items:flex-start;justify-content:space-between;gap:20px;margin-bottom:18px">
        <div>
          <div class="page-title">图片人工审核</div>
          <div class="page-sub">按槽位标注需要重做的图片，附带原因和参考图，融合工作流将只重新生成这些槽位</div>
        </div>
        <el-button @click="location.href='task.html?id=JOB-2026-0801-005'">返回任务详情</el-button>
      </div>

      <el-alert type="info" :closable="false" show-icon style="margin-bottom:20px" class="ap-alert">
        <template #title>
          <b>这批图片来自首轮 Coze 生图工作流，当前处于「人工审核」停留点</b>
        </template>
        标记不合格的图片并提交后，任务转入「图片优化」链路：融合工作流只重新生成被标记的槽位，其余图片原样保留。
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
