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
      const serviceError = ref('');

      // 物流配置表格数据
      const logisticsData = ref([]);

      // 数量报价表格数据
      const pricingData = ref([]);

      // 加载配置
      async function loadConfig() {
        loading.value = true;
        try {
          const config = await window.API.getOperationsConfig();
          applyConfig(config);
          serviceError.value = '';
        } catch (error) {
          serviceError.value = error.message || '无法连接运营配置服务';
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
          if (!row.style_code || !row.style_code.trim()) {
            ElementPlus.ElMessage.error(`物流配置第 ${i + 1} 行：款式编码不能为空`);
            return false;
          }
          if (!row.freight_template_name || !row.freight_template_name.trim()) {
            ElementPlus.ElMessage.error(`物流配置第 ${i + 1} 行：运费模板名称不能为空`);
            return false;
          }
          const styleCode = row.style_code.trim();
          if (seen.has(styleCode)) {
            ElementPlus.ElMessage.error(`物流配置第 ${i + 1} 行：款式编码重复`);
            return false;
          }
          seen.add(styleCode);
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
        logisticsData.value = (config.logistics_profiles || []).map(row => ({ ...row }));
        pricingData.value = (config.pricing_rules || []).map(row => ({ ...row }));
        dirty.value = false;
        Vue.nextTick(() => { trackingChanges.value = true; });
      }

      function normalizedLogistics() {
        return logisticsData.value.map(row => ({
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
      });
      onBeforeUnmount(() => window.removeEventListener('beforeunload', handleBeforeUnload));

      return {
        loading,
        saving,
        importing,
        downloading,
        importInput,
        dirty,
        serviceError,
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
        reload: loadConfig,
      };
    },
    template: `
      <div class="app-shell">
        <app-sidebar active="operations-config" />
        <main class="main-area operations-page">
          <div class="container">
            <header class="operations-header">
              <div>
                <div class="page-kicker">CONTROL / OPERATIONS</div>
                <h1 class="page-title">运营规则</h1>
                <p class="page-sub">维护草稿组装时使用的物流模板与阶梯报价规则。</p>
              </div>
              <div class="operations-header-actions">
                <el-button class="touch-target" @click="exportExcel" :loading="downloading" :disabled="loading || importing || Boolean(serviceError)">
                  <el-icon style="margin-right:5px"><Download /></el-icon>导出 Excel
                </el-button>
                <el-button class="touch-target" @click="importExcel" :loading="importing" :disabled="loading || saving">
                  <el-icon style="margin-right:5px"><Upload /></el-icon>导入 Excel
                </el-button>
                <input ref="importInput" type="file" accept=".xlsx" hidden @change="handleImportFile" />
              </div>
            </header>

            <section class="operations-overview" aria-label="运营配置概览">
              <div><span>配置状态</span><strong :class="{ dirty }">{{ dirty ? '有未保存修改' : serviceError ? '服务未连接' : '已与服务端同步' }}</strong></div>
              <div><span>物流规则</span><strong class="mono">{{ logisticsData.length }}</strong></div>
              <div><span>报价规则</span><strong class="mono">{{ pricingData.length }}</strong></div>
              <nav aria-label="配置分区"><a href="#logistics-rules">物流模板</a><a href="#pricing-rules">阶梯报价</a></nav>
            </section>

            <div v-if="serviceError && !loading && !logisticsData.length && !pricingData.length" class="service-state operations-service-state" role="alert">
              <span class="service-state-icon"><el-icon><Warning /></el-icon></span>
              <div><strong>运营配置服务暂不可用</strong><p>{{ serviceError }}</p></div>
              <el-button class="touch-target" @click="reload"><el-icon><Refresh /></el-icon>重新连接</el-button>
            </div>

            <div v-else class="operations-workspace" v-loading="loading">
              <section id="logistics-rules" class="operations-rule-section">
                <header class="operations-section-head">
                  <div><span class="section-index">01</span><div><h2>物流模板</h2><p>按款式编码选择发布时使用的 1688 运费模板。</p></div></div>
                  <el-button class="touch-target" @click="addLogistics"><el-icon><Plus /></el-icon>添加规则</el-button>
                </header>
                <div class="operations-rule-table logistics-table" role="table" aria-label="物流配置">
                  <div class="operations-rule-row operations-rule-columns" role="row">
                    <span>款式编码</span><span>运费模板名称</span><span>操作</span>
                  </div>
                  <div v-for="(row, index) in logisticsData" :key="'logistics-' + index" class="operations-rule-row" role="row">
                    <label><span class="mobile-field-label">款式编码</span><el-input v-model="row.style_code" placeholder="例如：贝雷帽" /></label>
                    <label><span class="mobile-field-label">运费模板名称</span><el-input v-model="row.freight_template_name" placeholder="例如：运费模板-气泡袋" /></label>
                    <el-button class="rule-delete" type="danger" text :aria-label="'删除第 ' + (index + 1) + ' 条物流规则'" @click="removeLogistics(index)"><el-icon><Delete /></el-icon></el-button>
                  </div>
                  <div v-if="logisticsData.length === 0" class="operations-rule-empty">
                    <span class="empty-index mono">01</span><div><strong>还没有物流规则</strong><p>添加款式编码和对应的运费模板后，草稿组装会自动引用。</p></div>
                    <el-button @click="addLogistics">添加第一条</el-button>
                  </div>
                </div>
              </section>

              <section id="pricing-rules" class="operations-rule-section">
                <header class="operations-section-head">
                  <div><span class="section-index">02</span><div><h2>阶梯报价</h2><p>同一款式可以按不同起批量配置多档单价。</p></div></div>
                  <el-button class="touch-target" @click="addPricing"><el-icon><Plus /></el-icon>添加规则</el-button>
                </header>
                <div class="operations-rule-table pricing-table" role="table" aria-label="数量报价">
                  <div class="operations-rule-row operations-rule-columns" role="row">
                    <span>款式编码</span><span>起批量</span><span>单价（元）</span><span>操作</span>
                  </div>
                  <div v-for="(row, index) in pricingData" :key="'pricing-' + index" class="operations-rule-row" role="row">
                    <label><span class="mobile-field-label">款式编码</span><el-input v-model="row.style_code" placeholder="例如：贝雷帽" /></label>
                    <label><span class="mobile-field-label">起批量</span><el-input-number v-model="row.begin_amount" :min="1" :controls="false" /></label>
                    <label><span class="mobile-field-label">单价（元）</span><el-input-number v-model="row.unit_price" :min="0" :precision="2" :controls="false" /></label>
                    <el-button class="rule-delete" type="danger" text :aria-label="'删除第 ' + (index + 1) + ' 条报价规则'" @click="removePricing(index)"><el-icon><Delete /></el-icon></el-button>
                  </div>
                  <div v-if="pricingData.length === 0" class="operations-rule-empty">
                    <span class="empty-index mono">02</span><div><strong>还没有报价规则</strong><p>添加款式、起批量与单价，支持为同一款式建立多档报价。</p></div>
                    <el-button @click="addPricing">添加第一条</el-button>
                  </div>
                </div>
              </section>
            </div>

            <div class="action-bar operations-save-dock">
              <div class="action-bar-inner">
                <div class="action-bar-hint">
                  <el-icon><InfoFilled /></el-icon>
                  {{ dirty ? '存在未保存修改，保存后应用于后续草稿组装' : serviceError ? '等待重新连接服务' : '当前页面与服务器配置一致' }}
                </div>
                <el-button class="touch-target command-primary" type="primary" @click="saveConfig" :loading="saving" :disabled="loading || importing || !dirty">
                  <el-icon style="margin-right:5px"><Check /></el-icon>保存配置
                </el-button>
              </div>
            </div>
          </div>
        </main>
      </div>
    `,
  };
}

// 导出供 HTML 使用
window.createOperationsConfigApp = createOperationsConfigApp;
