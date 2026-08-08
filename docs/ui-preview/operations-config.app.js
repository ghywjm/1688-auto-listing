// 静态预览专用：Vue 3 + Element Plus（CDN），所有数据为示例，不发起网络请求。
// 运营配置管理：物流配置 + 数量报价的表格编辑、Excel上传下载

const { createApp, ref, reactive, computed } = Vue;
const _iconsLib = window.ElementPlusIconsVue;

// 示例配置数据
const SAMPLE_CONFIG = {
  logistics_profiles: [
    { style_code: '贝雷帽', freight_template_name: '运费模版-气泡袋' },
    { style_code: '黑胶贝壳帽', freight_template_name: '指导运费-纸箱' },
    { style_code: '渔夫帽', freight_template_name: '运费模版-气泡袋' },
  ],
  pricing_rules: [
    { style_code: '贝雷帽', begin_amount: 1, unit_price: 8.24 },
    { style_code: '贝雷帽', begin_amount: 500, unit_price: 8.0 },
    { style_code: '贝雷帽', begin_amount: 2000, unit_price: 7.77 },
    { style_code: '黑胶贝壳帽', begin_amount: 1, unit_price: 12.5 },
    { style_code: '黑胶贝壳帽', begin_amount: 300, unit_price: 12.0 },
    { style_code: '渔夫帽', begin_amount: 1, unit_price: 15.8 },
  ],
};

const App = {
  components: { AppSidebar },
  setup() {
    const currentTaskId = ref(null);
    const loading = ref(false);
    const uploading = ref(false);

    // 物流配置表格数据
    const logisticsData = ref([...SAMPLE_CONFIG.logistics_profiles]);

    // 数量报价表格数据
    const pricingData = ref([...SAMPLE_CONFIG.pricing_rules]);

    // 编辑中的行（用于验证）
    const editingLogistics = ref(null);
    const editingPricing = ref(null);

    // 添加新物流配置行
    function addLogistics() {
      logisticsData.value.push({
        style_code: '',
        freight_template_name: '',
      });
    }

    // 删除物流配置行
    function removeLogistics(index) {
      logisticsData.value.splice(index, 1);
    }

    // 添加新数量报价行
    function addPricing() {
      pricingData.value.push({
        style_code: '',
        begin_amount: 1,
        unit_price: 0,
      });
    }

    // 删除数量报价行
    function removePricing(index) {
      pricingData.value.splice(index, 1);
    }

    // 校验物流配置数据
    function validateLogistics() {
      for (let i = 0; i < logisticsData.value.length; i++) {
        const row = logisticsData.value[i];
        if (!row.style_code || !row.style_code.trim()) {
          ElMessage.error(`第 ${i + 1} 行：款式编码不能为空`);
          return false;
        }
        if (!row.freight_template_name || !row.freight_template_name.trim()) {
          ElMessage.error(`第 ${i + 1} 行：运费模板名称不能为空`);
          return false;
        }
      }
      return true;
    }

    // 校验数量报价数据
    function validatePricing() {
      for (let i = 0; i < pricingData.value.length; i++) {
        const row = pricingData.value[i];
        if (!row.style_code || !row.style_code.trim()) {
          ElMessage.error(`第 ${i + 1} 行：款式编码不能为空`);
          return false;
        }
        if (!row.begin_amount || row.begin_amount <= 0) {
          ElMessage.error(`第 ${i + 1} 行：起订量必须大于0`);
          return false;
        }
        if (!row.unit_price || row.unit_price <= 0) {
          ElMessage.error(`第 ${i + 1} 行：单价必须大于0`);
          return false;
        }
      }

      // 检查同款式的数量报价是否单价递减
      const byStyle = {};
      pricingData.value.forEach(row => {
        if (!byStyle[row.style_code]) {
          byStyle[row.style_code] = [];
        }
        byStyle[row.style_code].push(row);
      });

      for (const styleCode in byStyle) {
        const rules = byStyle[styleCode].sort((a, b) => a.begin_amount - b.begin_amount);
        for (let i = 1; i < rules.length; i++) {
          if (rules[i].unit_price > rules[i - 1].unit_price) {
            ElMessage.error(`款式"${styleCode}"：起订量增加时单价不能上升`);
            return false;
          }
        }
      }

      return true;
    }

    // 保存配置（静态预览模拟）
    async function saveConfig() {
      if (!validateLogistics() || !validatePricing()) {
        return;
      }

      loading.value = true;

      // 静态预览：模拟API调用延迟
      await new Promise(resolve => setTimeout(resolve, 800));

      loading.value = false;
      ElMessage.success('配置保存成功！（静态预览模式）');

      /* 真实环境中的代码：
      try {
        const response = await fetch('/api/v2/operations-config', {
          method: 'PUT',
          headers: {
            'Content-Type': 'application/json',
            'X-API-Key': API_KEY,
          },
          body: JSON.stringify({
            logistics_profiles: logisticsData.value.map(row => ({
              '款式编码': row.style_code,
              '运费模板名称': row.freight_template_name,
            })),
            pricing_rules: pricingData.value.map(row => ({
              '款式编码': row.style_code,
              '起订量': row.begin_amount,
              '单价': row.unit_price,
            })),
          }),
        });

        if (response.ok) {
          ElMessage.success('配置保存成功！');
          await loadConfig(); // 重新加载
        } else {
          const error = await response.json();
          ElMessage.error('保存失败: ' + error.detail);
        }
      } catch (error) {
        ElMessage.error('保存失败: ' + error.message);
      } finally {
        loading.value = false;
      }
      */
    }

    // 下载配置Excel（静态预览模拟）
    function downloadExcel() {
      ElMessage.info('静态预览模式：无法下载实际文件');

      /* 真实环境中的代码：
      const link = document.createElement('a');
      link.href = '/api/v2/operations-config/download';
      link.download = 'operations.xlsx';
      link.click();
      */
    }

    // 上传Excel文件（静态预览模拟）
    async function handleFileUpload(file) {
      if (!file.name.endsWith('.xlsx')) {
        ElMessage.error('只支持 .xlsx 格式的Excel文件');
        return false;
      }

      uploading.value = true;

      // 静态预览：模拟上传延迟
      await new Promise(resolve => setTimeout(resolve, 1200));

      uploading.value = false;
      ElMessage.success('上传成功！（静态预览模式）');

      /* 真实环境中的代码：
      const formData = new FormData();
      formData.append('file', file);

      try {
        const response = await fetch('/api/v2/operations-config/upload', {
          method: 'POST',
          headers: {
            'X-API-Key': API_KEY,
          },
          body: formData,
        });

        if (response.ok) {
          const config = await response.json();
          logisticsData.value = config.logistics_profiles;
          pricingData.value = config.pricing_rules;
          ElMessage.success('上传成功！');
        } else {
          const error = await response.json();
          ElMessage.error('上传失败: ' + error.detail);
        }
      } catch (error) {
        ElMessage.error('上传失败: ' + error.message);
      } finally {
        uploading.value = false;
      }
      */

      return false; // 阻止自动上传
    }

    // 统计信息
    const stats = computed(() => ({
      totalStyles: new Set([
        ...logisticsData.value.map(r => r.style_code),
        ...pricingData.value.map(r => r.style_code),
      ].filter(s => s && s.trim())).size,
      logisticsCount: logisticsData.value.length,
      pricingCount: pricingData.value.length,
    }));

    return {
      currentTaskId,
      loading,
      uploading,
      logisticsData,
      pricingData,
      editingLogistics,
      editingPricing,
      stats,
      addLogistics,
      removeLogistics,
      addPricing,
      removePricing,
      saveConfig,
      downloadExcel,
      handleFileUpload,
    };
  },
  template: `
    <div class="app-shell">
      <app-sidebar active="operations-config" />
      <div class="main-area">
        <div class="container">
          <div style="display:flex;align-items:flex-end;justify-content:space-between;margin-bottom:20px">
            <div>
              <div class="page-title">运营配置管理</div>
              <div class="page-sub">在线编辑物流模板和数量报价，或批量上传Excel配置文件</div>
            </div>
            <div style="display:flex;gap:10px">
              <el-button @click="downloadExcel" :icon="_iconsLib.Download">
                下载Excel
              </el-button>
              <el-upload
                :auto-upload="false"
                :show-file-list="false"
                :on-change="handleFileUpload"
                accept=".xlsx"
              >
                <el-button type="primary" :loading="uploading" :icon="_iconsLib.Upload">
                  上传Excel
                </el-button>
              </el-upload>
            </div>
          </div>

          <!-- 统计卡片 -->
          <el-row :gutter="20" style="margin-bottom:20px">
            <el-col :span="8">
              <el-card shadow="hover">
                <div style="display:flex;align-items:center;justify-content:space-between">
                  <div>
                    <div style="font-size:13px;color:#909399;margin-bottom:5px">款式总数</div>
                    <div style="font-size:28px;font-weight:600;color:#303133">{{ stats.totalStyles }}</div>
                  </div>
                  <el-icon size="40" color="#409EFF"><Box /></el-icon>
                </div>
              </el-card>
            </el-col>
            <el-col :span="8">
              <el-card shadow="hover">
                <div style="display:flex;align-items:center;justify-content:space-between">
                  <div>
                    <div style="font-size:13px;color:#909399;margin-bottom:5px">物流配置</div>
                    <div style="font-size:28px;font-weight:600;color:#303133">{{ stats.logisticsCount }}</div>
                  </div>
                  <el-icon size="40" color="#67C23A"><Van /></el-icon>
                </div>
              </el-card>
            </el-col>
            <el-col :span="8">
              <el-card shadow="hover">
                <div style="display:flex;align-items:center;justify-content:space-between">
                  <div>
                    <div style="font-size:13px;color:#909399;margin-bottom:5px">报价规则</div>
                    <div style="font-size:28px;font-weight:600;color:#303133">{{ stats.pricingCount }}</div>
                  </div>
                  <el-icon size="40" color="#E6A23C"><PriceTag /></el-icon>
                </div>
              </el-card>
            </el-col>
          </el-row>

          <!-- 物流配置表格 -->
          <el-card shadow="never" style="margin-bottom:20px">
            <template #header>
              <div style="display:flex;align-items:center;justify-content:space-between">
                <span style="font-weight:600">物流配置</span>
                <el-button size="small" type="primary" :icon="_iconsLib.Plus" @click="addLogistics">
                  新增款式
                </el-button>
              </div>
            </template>
            <el-table :data="logisticsData" border stripe style="width:100%">
              <el-table-column type="index" label="#" width="60" align="center" />
              <el-table-column label="款式编码" min-width="200">
                <template #default="{ row }">
                  <el-input v-model="row.style_code" placeholder="请输入款式编码" clearable />
                </template>
              </el-table-column>
              <el-table-column label="运费模板名称" min-width="250">
                <template #default="{ row }">
                  <el-input v-model="row.freight_template_name" placeholder="请输入运费模板名称" clearable />
                </template>
              </el-table-column>
              <el-table-column label="操作" width="100" align="center">
                <template #default="{ $index }">
                  <el-button
                    type="danger"
                    size="small"
                    :icon="_iconsLib.Delete"
                    link
                    @click="removeLogistics($index)"
                  >
                    删除
                  </el-button>
                </template>
              </el-table-column>
            </el-table>
            <div v-if="logisticsData.length === 0" style="text-align:center;padding:40px;color:#909399">
              暂无物流配置，点击"新增款式"开始添加
            </div>
          </el-card>

          <!-- 数量报价表格 -->
          <el-card shadow="never" style="margin-bottom:20px">
            <template #header>
              <div style="display:flex;align-items:center;justify-content:space-between">
                <span style="font-weight:600">数量报价</span>
                <el-button size="small" type="primary" :icon="_iconsLib.Plus" @click="addPricing">
                  新增阶梯
                </el-button>
              </div>
            </template>
            <el-table :data="pricingData" border stripe style="width:100%">
              <el-table-column type="index" label="#" width="60" align="center" />
              <el-table-column label="款式编码" min-width="200">
                <template #default="{ row }">
                  <el-input v-model="row.style_code" placeholder="请输入款式编码" clearable />
                </template>
              </el-table-column>
              <el-table-column label="起订量" width="150">
                <template #default="{ row }">
                  <el-input-number
                    v-model="row.begin_amount"
                    :min="1"
                    :step="1"
                    controls-position="right"
                    style="width:100%"
                  />
                </template>
              </el-table-column>
              <el-table-column label="单价（元）" width="150">
                <template #default="{ row }">
                  <el-input-number
                    v-model="row.unit_price"
                    :min="0"
                    :precision="2"
                    :step="0.1"
                    controls-position="right"
                    style="width:100%"
                  />
                </template>
              </el-table-column>
              <el-table-column label="操作" width="100" align="center">
                <template #default="{ $index }">
                  <el-button
                    type="danger"
                    size="small"
                    :icon="_iconsLib.Delete"
                    link
                    @click="removePricing($index)"
                  >
                    删除
                  </el-button>
                </template>
              </el-table-column>
            </el-table>
            <div v-if="pricingData.length === 0" style="text-align:center;padding:40px;color:#909399">
              暂无数量报价，点击"新增阶梯"开始添加
            </div>
          </el-card>

          <!-- 保存按钮 -->
          <div style="text-align:center;padding:20px 0">
            <el-button
              type="primary"
              size="large"
              :loading="loading"
              :icon="_iconsLib.Select"
              @click="saveConfig"
              style="padding:12px 40px"
            >
              保存配置
            </el-button>
          </div>

          <!-- 提示信息 -->
          <el-alert
            type="info"
            :closable="false"
            style="margin-top:20px"
          >
            <template #title>
              <div style="font-size:13px">
                <strong>使用提示：</strong>
                <ul style="margin:8px 0 0 20px;line-height:1.8">
                  <li>物流配置：每个款式对应一个运费模板</li>
                  <li>数量报价：同款式可设置多个阶梯，起订量增加时单价应递减</li>
                  <li>Excel上传：支持批量导入，自动校验格式和数据完整性</li>
                  <li>保存前会自动校验数据，确保符合规范</li>
                </ul>
              </div>
            </template>
          </el-alert>
        </div>
      </div>
    </div>
  `,
};

createApp(App)
  .use(ElementPlus)
  .mount('#app');

// 注册全局图标
for (const [key, component] of Object.entries(_iconsLib)) {
  app.component(key, component);
}
