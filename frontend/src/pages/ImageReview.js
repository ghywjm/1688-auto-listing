// 图片审核页逻辑
// 审核生成的图片，标记不合格项并提交优化请求

const { createApp, ref, reactive, computed, onMounted } = Vue;

// 不合格原因标签
const REASON_TAGS = [
  '模特/姿势不自然',
  '背景杂乱',
  '色差/偏色',
  '构图裁切问题',
  '风格与其他图不统一',
  '细节模糊',
  '文字水印遮挡',
  '其它'
];

// 构建槽位列表
function buildSlots(prefix, count) {
  return Array.from({ length: count }, (_, i) => ({ slot: `${prefix}${i + 1}` }));
}

// 图片分组
const GROUPS = [
  { key: 'main', title: '主图', hint: '商品主图轮播，1688 展示区顶部', slots: buildSlots('主图', 5) },
  { key: 'detail', title: '详情图', hint: '详情页正文长图，按顺序拼接', slots: buildSlots('详情图', 8) },
  { key: 'sku', title: 'SKU 图', hint: '销售属性（颜色）对应的选择缩略图', slots: buildSlots('SKU图', 3) },
];

function createImageReviewApp() {
  return {
    components: { AppSidebar: window.AppSidebar },
    setup() {
      const loading = ref(false);
      const taskId = new URLSearchParams(location.search).get('id');

      // 标记的不合格图片 { [slot]: { tags: [], text: '', referenceUrls: [] } }
      const flags = reactive({});

      // 对话框状态
      const dialogVisible = ref(false);
      const activeSlot = ref('');
      const dialogTags = ref([]);
      const dialogText = ref('');
      const dialogFileList = ref([]);
      const uploading = ref(false);

      // 统计
      const totalSlots = computed(() => GROUPS.reduce((n, g) => n + g.slots.length, 0));
      const flaggedCount = computed(() => Object.keys(flags).length);
      const okCount = computed(() => totalSlots.value - flaggedCount.value);

      // 判断槽位是否被标记
      function isFlagged(slot) {
        return !!flags[slot];
      }

      // 打开标记对话框
      function openDialog(slot) {
        activeSlot.value = slot;
        const existing = flags[slot];
        dialogTags.value = existing ? [...existing.tags] : [];
        dialogText.value = existing ? existing.text : '';
        dialogFileList.value = [];
        dialogVisible.value = true;
      }

      // 关闭对话框
      function closeDialog() {
        dialogVisible.value = false;
      }

      // 保存标记
      async function saveFlag() {
        if (dialogTags.value.length === 0) {
          ElementPlus.ElMessage.warning('请至少选择一个不合格原因');
          return;
        }

        uploading.value = true;
        const referenceUrls = [];

        try {
          // 上传参考图
          for (const file of dialogFileList.value) {
            const formData = new FormData();
            formData.append('file', file.raw);

            const response = await fetch(
              `${window.API.BASE_URL}/tasks/${taskId}/images/upload-reference`,
              {
                method: 'POST',
                headers: { 'X-API-Key': window.API.API_KEY },
                body: formData
              }
            );

            if (!response.ok) {
              throw new Error('上传失败');
            }

            const data = await response.json();
            referenceUrls.push(data.url);
          }

          // 保存标记
          flags[activeSlot.value] = {
            tags: [...dialogTags.value],
            text: dialogText.value.trim(),
            referenceUrls: referenceUrls,
          };

          dialogVisible.value = false;
          ElementPlus.ElMessage.success(
            `已标记 ${activeSlot.value} 待优化${referenceUrls.length > 0 ? ` (${referenceUrls.length} 张参考图)` : ''}`
          );
        } catch (error) {
          ElementPlus.ElMessage.error(`保存失败: ${error.message}`);
        } finally {
          uploading.value = false;
        }
      }

      // 取消标记
      function unflag() {
        delete flags[activeSlot.value];
        dialogVisible.value = false;
        ElementPlus.ElMessage.info(`已取消 ${activeSlot.value} 的标记`);
      }

      // 文件选择处理
      function handleFileChange(file, fileList) {
        dialogFileList.value = fileList.slice(0, 3); // 最多 3 张
      }

      // 审核通过
      async function approve() {
        try {
          await window.API.approveImages(taskId);

          ElementPlus.ElMessageBox.alert(
            '审核通过！任务将按当前图片直接推进到「资产准备」阶段。',
            '审核通过',
            {
              confirmButtonText: '返回任务详情',
              callback: () => {
                location.href = `task.html?id=${taskId}`;
              }
            }
          );
        } catch (error) {
          ElementPlus.ElMessage.error(`审核通过失败: ${error.message}`);
        }
      }

      // 提交优化请求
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
          await window.API.optimizeImages(taskId, targets);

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
                // 5分钟后提示刷新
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
        } catch (error) {
          ElementPlus.ElMessage.error(`提交失败: ${error.message}`);
        }
      }

      return {
        loading,
        taskId,
        GROUPS,
        REASON_TAGS,
        flags,
        dialogVisible,
        activeSlot,
        dialogTags,
        dialogText,
        dialogFileList,
        uploading,
        totalSlots,
        flaggedCount,
        okCount,
        isFlagged,
        openDialog,
        closeDialog,
        saveFlag,
        unflag,
        handleFileChange,
        approve,
        submitOptimize,
      };
    },
    template: `
      <div class="app-shell">
        <app-sidebar active="tasks" />
        <div class="main-area">
          <div class="container">
            <div class="breadcrumb">
              <a href="index.html">任务列表</a> /
              <a :href="'task.html?id=' + taskId">{{ taskId }}</a> /
              图片审核
            </div>
            <div class="page-title">图片审核</div>
            <div class="page-sub" style="margin-bottom:24px">
              逐个审核 AI 生成的图片，标记不合格项并提供参考图，或直接通过审核
            </div>

            <!-- 统计卡片 -->
            <el-row :gutter="14" style="margin-bottom:24px">
              <el-col :span="8">
                <el-card shadow="never" :body-style="{padding:'16px 18px'}">
                  <div style="font-size:12px;color:var(--fg-muted)">全部槽位</div>
                  <div class="mono" style="font-size:26px;font-weight:600;margin-top:6px">
                    {{ totalSlots }}
                  </div>
                </el-card>
              </el-col>
              <el-col :span="8">
                <el-card shadow="never" :body-style="{padding:'16px 18px'}">
                  <div style="font-size:12px;color:var(--fg-muted)">待优化</div>
                  <div class="mono" style="font-size:26px;font-weight:600;margin-top:6px;color:var(--s-amber)">
                    {{ flaggedCount }}
                  </div>
                </el-card>
              </el-col>
              <el-col :span="8">
                <el-card shadow="never" :body-style="{padding:'16px 18px'}">
                  <div style="font-size:12px;color:var(--fg-muted)">合格</div>
                  <div class="mono" style="font-size:26px;font-weight:600;margin-top:6px;color:var(--s-green)">
                    {{ okCount }}
                  </div>
                </el-card>
              </el-col>
            </el-row>

            <!-- 图片分组 -->
            <el-card shadow="never" v-for="group in GROUPS" :key="group.key" style="margin-bottom:16px">
              <template #header>
                <div style="display:flex;align-items:center;justify-content:space-between">
                  <div>
                    <strong>{{ group.title }}</strong>
                    <span style="color:var(--fg-muted);font-size:13px;margin-left:10px">
                      {{ group.hint }}
                    </span>
                  </div>
                  <span class="mono" style="color:var(--fg-subtle);font-size:12px">
                    {{ group.slots.length }} 个槽位
                  </span>
                </div>
              </template>

              <div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(180px,1fr));gap:14px">
                <div v-for="item in group.slots" :key="item.slot"
                     style="border:1px solid var(--border);border-radius:var(--radius);overflow:hidden;cursor:pointer"
                     :style="{ borderColor: isFlagged(item.slot) ? 'var(--s-amber)' : 'var(--border)' }"
                     @click="openDialog(item.slot)">
                  <div style="aspect-ratio:1;background:var(--surface-2);display:flex;align-items:center;justify-content:center;position:relative">
                    <el-icon size="32" color="var(--fg-subtle)"><Picture /></el-icon>
                    <el-tag v-if="isFlagged(item.slot)"
                            type="warning"
                            size="small"
                            style="position:absolute;top:8px;right:8px">
                      待优化
                    </el-tag>
                  </div>
                  <div style="padding:10px 12px;background:var(--surface);border-top:1px solid var(--border)">
                    <div class="mono" style="font-size:13px;font-weight:500">{{ item.slot }}</div>
                    <div v-if="isFlagged(item.slot)" style="font-size:11px;color:var(--s-amber);margin-top:4px">
                      {{ flags[item.slot].tags.join(', ') }}
                    </div>
                  </div>
                </div>
              </div>
            </el-card>

            <!-- 标记对话框 -->
            <el-dialog v-model="dialogVisible" :title="'标记槽位：' + activeSlot" width="600px">
              <el-form label-position="top">
                <el-form-item label="不合格原因（可多选）" required>
                  <el-checkbox-group v-model="dialogTags">
                    <el-checkbox v-for="tag in REASON_TAGS" :key="tag" :label="tag" />
                  </el-checkbox-group>
                </el-form-item>

                <el-form-item label="补充说明">
                  <el-input v-model="dialogText"
                            type="textarea"
                            :rows="3"
                            placeholder="详细描述问题，帮助 AI 更准确地优化" />
                </el-form-item>

                <el-form-item label="参考图（可选，最多 3 张）">
                  <el-upload
                    :file-list="dialogFileList"
                    :on-change="handleFileChange"
                    :auto-upload="false"
                    list-type="picture-card"
                    multiple
                    :limit="3"
                    accept="image/*">
                    <el-icon><Plus /></el-icon>
                  </el-upload>
                </el-form-item>
              </el-form>

              <template #footer>
                <div style="display:flex;justify-content:space-between">
                  <el-button v-if="isFlagged(activeSlot)" @click="unflag">取消标记</el-button>
                  <div style="flex:1"></div>
                  <el-button @click="closeDialog">取消</el-button>
                  <el-button type="primary" @click="saveFlag" :loading="uploading">确定</el-button>
                </div>
              </template>
            </el-dialog>

            <!-- 底部操作栏 -->
            <div class="action-bar">
              <div class="action-bar-inner">
                <div class="action-bar-hint">
                  <el-icon><InfoFilled /></el-icon>
                  点击图片槽位标记不合格项，或直接通过审核
                </div>
                <div style="display:flex;gap:10px">
                  <el-button @click="submitOptimize"
                             :disabled="flaggedCount === 0"
                             type="warning">
                    <el-icon style="margin-right:5px"><Edit /></el-icon>
                    提交优化 ({{ flaggedCount }})
                  </el-button>
                  <el-button type="primary" @click="approve">
                    <el-icon style="margin-right:5px"><Check /></el-icon>
                    审核通过
                  </el-button>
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
window.createImageReviewApp = createImageReviewApp;
