// 运营配置页逻辑
// 管理物流配置和数量报价规则

const { ref, watch, onMounted, onBeforeUnmount } = Vue;

function createOperationsConfigApp() {
  return {
    components: { AppSidebar: window.AppSidebar },
    setup() {
      const loading = ref(false);
      const saving = ref(false);
      const importing = ref(false);
      const downloading = ref(false);
      const importInput = ref(null);
      const dirty = ref(false);
      const trackingChanges = ref(false);

      // 物流配置表格数据
      const logisticsData = ref([]);
      const shops = ref([]);

      // 数量报价表格数据
      const pricingData = ref([]);

      // 加载配置
      async function loadConfig() {
        loading.value = true;
        try {
          const config = await window.API.getOperationsConfig();
          applyConfig(config);
        } catch (error) {
          ElementPlus.ElMessage.error(`加载配置失败: ${error.message}`);
        } finally {
          loading.value = false;
        }
      }

      async function loadShops() {
        try {
          const result = await window.API.listShops({ activeOnly: false });
          shops.value = result.shops || [];
        } catch (error) {
          ElementPlus.ElMessage.error(`加载店铺失败: ${error.message}`);
        }
      }

      // 保存配置
      async function saveConfig() {
        if (!validateLogistics() || !validatePricing()) {
          return;
        }

        saving.value = true;
        try {
          const config = await window.API.updateOperationsConfig({
            logistics_profiles: normalizedLogistics(),
            pricing_rules: normalizedPricing(),
          });
          applyConfig(config);
          ElementPlus.ElMessage.success('配置已保存');
        } catch (error) {
          ElementPlus.ElMessage.error(`保存失败: ${error.message}`);
        } finally {
          saving.value = false;
        }
      }

      // 添加新物流配置行
      function addLogistics() {
        logisticsData.value.push({
          shop_id: '*',
          style_code: '',
          freight_template_name: '',
        });
      }

      // 删除物流配置行
      function removeLogistics(index) {
        ElementPlus.ElMessageBox.confirm('确定删除这条物流配置吗？', '提示', {
          type: 'warning'
        }).then(() => {
          logisticsData.value.splice(index, 1);
        }).catch(() => {});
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
        ElementPlus.ElMessageBox.confirm('确定删除这条报价规则吗？', '提示', {
          type: 'warning'
        }).then(() => {
          pricingData.value.splice(index, 1);
        }).catch(() => {});
      }

      // 校验物流配置
      function validateLogistics() {
        if (logisticsData.value.length === 0) {
          ElementPlus.ElMessage.error('至少需要一条物流配置');
          return false;
        }
        const seen = new Set();
        for (let i = 0; i < logisticsData.value.length; i++) {
          const row = logisticsData.value[i];
          if (!row.shop_id || !row.shop_id.trim()) {
            ElementPlus.ElMessage.error(`物流配置第 ${i + 1} 行：适用店铺不能为空`);
            return false;
          }
          if (!row.style_code || !row.style_code.trim()) {
            ElementPlus.ElMessage.error(`物流配置第 ${i + 1} 行：款式编码不能为空`);
            return false;
          }
          if (!row.freight_template_name || !row.freight_template_name.trim()) {
            ElementPlus.ElMessage.error(`物流配置第 ${i + 1} 行：运费模板名称不能为空`);
            return false;
          }
          const key = `${row.shop_id.trim()}::${row.style_code.trim()}`;
          if (seen.has(key)) {
            ElementPlus.ElMessage.error(`物流配置第 ${i + 1} 行：同一店铺的款式编码重复`);
            return false;
          }
          seen.add(key);
        }
        return true;
      }

      // 校验数量报价
      function validatePricing() {
        if (pricingData.value.length === 0) {
          ElementPlus.ElMessage.error('至少需要一条数量报价规则');
          return false;
        }
        const seen = new Set();
        for (let i = 0; i < pricingData.value.length; i++) {
          const row = pricingData.value[i];
          if (!row.style_code || !row.style_code.trim()) {
            ElementPlus.ElMessage.error(`数量报价第 ${i + 1} 行：款式编码不能为空`);
            return false;
          }
          if (row.begin_amount <= 0) {
            ElementPlus.ElMessage.error(`数量报价第 ${i + 1} 行：起批量必须大于 0`);
            return false;
          }
          if (row.unit_price <= 0) {
            ElementPlus.ElMessage.error(`数量报价第 ${i + 1} 行：单价必须大于 0`);
            return false;
          }
          const key = `${row.style_code.trim()}::${Number(row.begin_amount)}`;
          if (seen.has(key)) {
            ElementPlus.ElMessage.error(`数量报价第 ${i + 1} 行：同一款式的起订量重复`);
            return false;
          }
          seen.add(key);
        }
        return true;
      }

      function applyConfig(config) {
        trackingChanges.value = false;
        logisticsData.value = (config.logistics_profiles || []).map(row => ({
          ...row,
          shop_id: row.shop_id || '*',
        }));
        pricingData.value = (config.pricing_rules || []).map(row => ({ ...row }));
        dirty.value = false;
        Vue.nextTick(() => { trackingChanges.value = true; });
      }

      function normalizedLogistics() {
        return logisticsData.value.map(row => ({
          shop_id: row.shop_id.trim(),
          style_code: row.style_code.trim(),
          freight_template_name: row.freight_template_name.trim(),
        }));
      }

      function normalizedPricing() {
        return pricingData.value.map(row => ({
          style_code: row.style_code.trim(),
          begin_amount: Number(row.begin_amount),
          unit_price: Number(row.unit_price),
        }));
      }

      async function exportExcel() {
        downloading.value = true;
        try {
          const blob = await window.API.downloadOperationsConfig();
          const url = URL.createObjectURL(blob);
          const anchor = document.createElement('a');
          anchor.href = url;
          anchor.download = 'operations.xlsx';
          document.body.appendChild(anchor);
          anchor.click();
          anchor.remove();
          URL.revokeObjectURL(url);
          ElementPlus.ElMessage.success('运营配置已导出');
        } catch (error) {
          ElementPlus.ElMessage.error(`导出失败: ${error.message}`);
        } finally {
          downloading.value = false;
        }
      }

      function importExcel() {
        importInput.value?.click();
      }

      async function handleImportFile(event) {
        const input = event.target;
        const file = input.files?.[0];
        input.value = '';
        if (!file) return;
        if (!file.name.toLowerCase().endsWith('.xlsx')) {
          ElementPlus.ElMessage.error('只支持 .xlsx 格式的运营配置文件');
          return;
        }
        importing.value = true;
        try {
          const config = await window.API.uploadOperationsConfig(file);
          applyConfig(config);
          ElementPlus.ElMessage.success('Excel 已校验并导入，配置已生效');
        } catch (error) {
          ElementPlus.ElMessage.error(`导入失败: ${error.message}`);
        } finally {
          importing.value = false;
        }
      }

      function handleBeforeUnload(event) {
        if (!dirty.value) return;
        event.preventDefault();
        event.returnValue = '';
      }

      watch([logisticsData, pricingData], () => {
        if (trackingChanges.value) dirty.value = true;
      }, { deep: true });

      onMounted(() => {
        window.addEventListener('beforeunload', handleBeforeUnload);
        loadConfig();
        loadShops();
      });
      onBeforeUnmount(() => window.removeEventListener('beforeunload', handleBeforeUnload));

      return {
        loading,
        saving,
        importing,
        downloading,
        importInput,
        dirty,
        shops,
        logisticsData,
        pricingData,
        addLogistics,
        removeLogistics,
        addPricing,
        removePricing,
        saveConfig,
        exportExcel,
        importExcel,
        handleImportFile,
      };
    },
    template: `
      <div class="app-shell">
        <app-sidebar active="operations-config" />
        <div class="main-area">
          <div class="container">
            <div style="display:flex;align-items:flex-end;justify-content:space-between;margin-bottom:20px">
              <div>
                <div class="page-title">运营配置</div>
                <div class="page-sub">管理物流配置和数量报价规则，应用于草稿组装阶段</div>
              </div>
              <div style="display:flex;gap:10px">
                <el-button @click="exportExcel" :loading="downloading" :disabled="loading || importing">
                  <el-icon style="margin-right:5px"><Download /></el-icon>导出 Excel
                </el-button>
                <el-button @click="importExcel" :loading="importing" :disabled="loading || saving">
                  <el-icon style="margin-right:5px"><Upload /></el-icon>导入 Excel
                </el-button>
                <input ref="importInput" type="file" accept=".xlsx" hidden @change="handleImportFile" />
              </div>
            </div>

            <!-- 物流配置 -->
            <el-card shadow="never" style="margin-bottom:16px" v-loading="loading">
              <template #header>
                <div style="display:flex;align-items:center;justify-content:space-between">
                  <strong>物流配置</strong>
                  <el-button size="small" @click="addLogistics">
                    <el-icon style="margin-right:3px"><Plus /></el-icon>添加
                  </el-button>
                </div>
              </template>

              <el-table :data="logisticsData" border>
                <el-table-column label="适用店铺" min-width="220">
                  <template #default="{row}">
                    <el-select v-model="row.shop_id" placeholder="选择店铺" style="width:100%">
                      <el-option label="全部店铺（通配）" value="*" />
                      <el-option
                        v-for="shop in shops"
                        :key="shop.shop_id"
                        :label="shop.shop_name + ' (' + shop.shop_id + ')'"
                        :value="shop.shop_id" />
                    </el-select>
                  </template>
                </el-table-column>
                <el-table-column label="款式编码" min-width="200">
                  <template #default="{row}">
                    <el-input v-model="row.style_code" placeholder="例如 贝雷帽" />
                  </template>
                </el-table-column>
                <el-table-column label="运费模板名称" min-width="200">
                  <template #default="{row}">
                    <el-input v-model="row.freight_template_name" placeholder="例如 运费模版-气泡袋" />
                  </template>
                </el-table-column>
                <el-table-column label="操作" width="100" align="center">
                  <template #default="{$index}">
                    <el-button type="danger" size="small" text @click="removeLogistics($index)">
                      删除
                    </el-button>
                  </template>
                </el-table-column>
              </el-table>

              <el-empty v-if="logisticsData.length === 0" description="暂无物流配置" />
            </el-card>

            <!-- 数量报价 -->
            <el-card shadow="never" style="margin-bottom:16px" v-loading="loading">
              <template #header>
                <div style="display:flex;align-items:center;justify-content:space-between">
                  <strong>数量报价</strong>
                  <el-button size="small" @click="addPricing">
                    <el-icon style="margin-right:3px"><Plus /></el-icon>添加
                  </el-button>
                </div>
              </template>

              <el-table :data="pricingData" border>
                <el-table-column label="款式编码" min-width="200">
                  <template #default="{row}">
                    <el-input v-model="row.style_code" placeholder="例如 贝雷帽" />
                  </template>
                </el-table-column>
                <el-table-column label="起批量" width="150">
                  <template #default="{row}">
                    <el-input-number v-model="row.begin_amount" :min="1" :controls="false" style="width:100%" />
                  </template>
                </el-table-column>
                <el-table-column label="单价（元）" width="150">
                  <template #default="{row}">
                    <el-input-number v-model="row.unit_price" :min="0" :precision="2" :controls="false" style="width:100%" />
                  </template>
                </el-table-column>
                <el-table-column label="操作" width="100" align="center">
                  <template #default="{$index}">
                    <el-button type="danger" size="small" text @click="removePricing($index)">
                      删除
                    </el-button>
                  </template>
                </el-table-column>
              </el-table>

              <el-empty v-if="pricingData.length === 0" description="暂无报价规则" />
            </el-card>

            <!-- 底部操作栏 -->
            <div class="action-bar">
              <div class="action-bar-inner">
                <div class="action-bar-hint">
                  <el-icon><InfoFilled /></el-icon>
                  {{ dirty ? '存在未保存修改' : '当前页面与服务器配置一致' }}
                </div>
                <el-button type="primary" @click="saveConfig" :loading="saving" :disabled="loading || importing || !dirty">
                  <el-icon style="margin-right:5px"><Check /></el-icon>保存配置
                </el-button>
              </div>
            </div>
          </div>
        </div>
      </div>
    `,
  };
}

// 导出供 HTML 使用
window.createOperationsConfigApp = createOperationsConfigApp;
