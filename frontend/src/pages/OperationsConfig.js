// 运营配置页逻辑
// 管理物流配置和数量报价规则

const { createApp, ref, reactive, computed } = Vue;

function createOperationsConfigApp() {
  return {
    components: { AppSidebar: window.AppSidebar },
    setup() {
      const loading = ref(false);
      const saving = ref(false);

      // 物流配置表格数据
      const logisticsData = ref([]);

      // 数量报价表格数据
      const pricingData = ref([]);

      // 加载配置
      async function loadConfig() {
        loading.value = true;
        try {
          // TODO: 从后端加载配置
          // const config = await window.API.getOperationsConfig();
          // logisticsData.value = config.logistics_profiles || [];
          // pricingData.value = config.pricing_rules || [];

          // 临时示例数据
          logisticsData.value = [
            { style_code: '贝雷帽', freight_template_name: '运费模版-气泡袋' },
            { style_code: '黑胶贝壳帽', freight_template_name: '指导运费-纸箱' },
          ];
          pricingData.value = [
            { style_code: '贝雷帽', begin_amount: 1, unit_price: 8.24 },
            { style_code: '贝雷帽', begin_amount: 500, unit_price: 8.0 },
            { style_code: '黑胶贝壳帽', begin_amount: 1, unit_price: 12.5 },
          ];
        } catch (error) {
          ElementPlus.ElMessage.error(`加载配置失败: ${error.message}`);
        } finally {
          loading.value = false;
        }
      }

      // 保存配置
      async function saveConfig() {
        if (!validateLogistics() || !validatePricing()) {
          return;
        }

        saving.value = true;
        try {
          // TODO: 保存到后端
          // await window.API.saveOperationsConfig({
          //   logistics_profiles: logisticsData.value,
          //   pricing_rules: pricingData.value,
          // });

          await new Promise(resolve => setTimeout(resolve, 500));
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
        for (let i = 0; i < logisticsData.value.length; i++) {
          const row = logisticsData.value[i];
          if (!row.style_code || !row.style_code.trim()) {
            ElementPlus.ElMessage.error(`物流配置第 ${i + 1} 行：款式编码不能为空`);
            return false;
          }
          if (!row.freight_template_name || !row.freight_template_name.trim()) {
            ElementPlus.ElMessage.error(`物流配置第 ${i + 1} 行：运费模板名称不能为空`);
            return false;
          }
        }
        return true;
      }

      // 校验数量报价
      function validatePricing() {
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
        }
        return true;
      }

      // 导出为 Excel（模拟）
      function exportExcel() {
        ElementPlus.ElMessage.info('Excel 导出功能待实现');
        // TODO: 实现 Excel 导出
      }

      // 从 Excel 导入（模拟）
      function importExcel() {
        ElementPlus.ElMessage.info('Excel 导入功能待实现');
        // TODO: 实现 Excel 导入
      }

      // 组件挂载时加载
      Vue.onMounted(() => {
        loadConfig();
      });

      return {
        loading,
        saving,
        logisticsData,
        pricingData,
        addLogistics,
        removeLogistics,
        addPricing,
        removePricing,
        saveConfig,
        exportExcel,
        importExcel,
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
                <el-button @click="exportExcel">
                  <el-icon style="margin-right:5px"><Download /></el-icon>导出 Excel
                </el-button>
                <el-button @click="importExcel">
                  <el-icon style="margin-right:5px"><Upload /></el-icon>导入 Excel
                </el-button>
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
                  配置修改后需保存才能生效
                </div>
                <el-button type="primary" @click="saveConfig" :loading="saving">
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
