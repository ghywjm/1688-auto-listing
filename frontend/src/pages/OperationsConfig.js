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
      const serviceError = ref('');
      const importInput = ref(null);
      const dirty = ref(false);
      const trackingChanges = ref(false);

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
        serviceError,
        importInput,
        dirty,
        logisticsData,
        pricingData,
        addLogistics,
        removeLogistics,
        addPricing,
        removePricing,
        loadConfig,
        saveConfig,
        exportExcel,
        importExcel,
        handleImportFile,
      };
    },
    template: `
      <div class="app-shell operations-command-page">
        <app-sidebar active="operations-config" />
        <main class="main-area">
          <div class="container">
            <header class="config-head">
              <div>
                <div class="eyebrow">CONTROL / OPERATIONS</div>
                <h1 class="page-title">运营配置</h1>
                <p class="head-copy">维护草稿组装会读取的物流模板和阶梯报价。规则保存后，后续任务会按款式编码匹配并写入发布草稿。</p>
              </div>
              <div class="head-status"><div class="head-status-line"><strong>当前配置</strong><span class="status-dot" :class="{dirty}">{{ dirty ? '待保存' : '已同步' }}</span></div><small>operations.xlsx · 实时配置</small></div>
            </header>
            <div class="page-actions">
              <el-button class="sample-button" @click="importExcel" :loading="importing" :disabled="loading || saving"><el-icon><Upload /></el-icon>导入 Excel</el-button>
              <el-button class="sample-button" @click="exportExcel" :loading="downloading" :disabled="loading || importing"><el-icon><Download /></el-icon>导出 Excel</el-button>
              <input ref="importInput" type="file" accept=".xlsx" hidden @change="handleImportFile" />
            </div>
            <div class="summary-strip">
              <div class="summary-item"><span>配置状态</span><strong :class="dirty ? 'dirty' : 'ok'">{{ dirty ? '存在未保存修改' : '已与服务端同步' }}</strong></div>
              <div class="summary-item"><span>物流规则</span><strong class="mono">{{ logisticsData.length }}</strong></div>
              <div class="summary-item"><span>报价规则</span><strong class="mono">{{ pricingData.length }}</strong></div>
              <div class="summary-item"><span>生效范围</span><strong>后续草稿组装</strong></div>
            </div>
            <div v-if="serviceError" class="service-state operations-rule-empty" role="alert"><div><strong>服务暂不可用</strong><p>{{ serviceError }}</p></div><el-button class="sample-button" @click="loadConfig">重新连接</el-button></div>
            <div class="config-layout" v-loading="loading">
              <div class="rule-stack">
                <!-- 运营规则：物流模板与阶梯报价 -->
                <section class="rule-panel">
                  <header class="panel-head"><div class="panel-head-main"><span class="panel-index">01</span><div><h2>物流模板</h2><p>按款式编码选择发布时使用的 1688 运费模板。</p></div></div><div class="toolbar"><span class="panel-meta">logistics_profiles</span><el-button class="sample-button" size="small" @click="addLogistics"><el-icon><Plus /></el-icon>添加规则</el-button></div></header>
                  <div class="rule-table"><div class="rule-row logistics-row rule-header"><span>款式编码</span><span>运费模板名称</span><span>操作</span></div>
                    <div v-for="(row, index) in logisticsData" :key="'l-'+index" class="rule-row logistics-row"><div class="rule-field"><label>款式编码</label><el-input v-model="row.style_code" placeholder="例如 BERET-BLK" /></div><div class="rule-field"><label>运费模板名称</label><el-input v-model="row.freight_template_name" placeholder="例如 成人帽标准运费" /></div><el-button class="rule-delete" text @click="removeLogistics(index)">删除</el-button></div>
                    <div v-if="!logisticsData.length" class="rule-empty"><div><strong>还没有物流规则</strong><p>添加款式编码和对应的运费模板后，草稿组装会自动引用。</p></div><el-button class="sample-button" @click="addLogistics">添加第一条</el-button></div>
                  </div>
                </section>
                <section class="rule-panel">
                  <header class="panel-head"><div class="panel-head-main"><span class="panel-index">02</span><div><h2>阶梯报价</h2><p>同一款式可以按不同起批量配置多档单价，最终由属性结果决定是否启用。</p></div></div><div class="toolbar"><span class="panel-meta">pricing_rules</span><el-button class="sample-button" size="small" @click="addPricing"><el-icon><Plus /></el-icon>添加规则</el-button></div></header>
                  <div class="rule-table"><div class="rule-row pricing-row rule-header"><span>款式编码</span><span>起批量</span><span>单价（元）</span><span>操作</span></div>
                    <div v-for="(row, index) in pricingData" :key="'p-'+index" class="rule-row pricing-row"><div class="rule-field"><label>款式编码</label><el-input v-model="row.style_code" placeholder="例如 BERET-BLK" /></div><div class="rule-field"><label>起批量</label><el-input-number v-model="row.begin_amount" :min="1" :controls="false" /></div><div class="rule-field"><label>单价（元）</label><el-input-number v-model="row.unit_price" :min="0" :precision="2" :controls="false" /></div><el-button class="rule-delete" text @click="removePricing(index)">删除</el-button></div>
                    <div v-if="!pricingData.length" class="rule-empty"><div><strong>还没有报价规则</strong><p>添加款式、起批量与单价，支持为同一款式建立多档报价。</p></div><el-button class="sample-button" @click="addPricing">添加第一条</el-button></div>
                  </div>
                </section>
              </div>
              <aside class="rail-stack">
                <article class="rail-panel"><header class="rail-head"><strong>生效链路</strong><span>runtime</span></header><div class="rail-body impact-list"><div class="impact-step"><i>01</i><div><strong>保存配置</strong><small>写入运营工作并生成版本。</small></div></div><div class="impact-step"><i>02</i><div><strong>草稿组装</strong><small>按款式编码匹配报价和物流模板。</small></div></div><div class="impact-step"><i>03</i><div><strong>发布前核验</strong><small>校验模板存在、价格格式和必填字段。</small></div></div></div></article>
                <article class="rail-panel"><header class="rail-head"><strong>当前校验</strong><span>checks</span></header><div class="rail-body check-list"><div class="check-item"><i>✓</i><div><strong>款式编码唯一</strong><small>同一配置表内不允许重复。</small></div></div><div class="check-item"><i>✓</i><div><strong>报价起批量有效</strong><small>必须是大于 0 的整数。</small></div></div><div class="check-item"><i>✓</i><div><strong>运费模板非空</strong><small>正式组装时还会和模板接口匹配。</small></div></div></div></article>
                <article class="rail-panel"><header class="rail-head"><strong>配置边界</strong><span>scope</span></header><div class="rail-body"><p class="config-note">页面只维护运营工作流。商品名称、类目、同行属性、Schema 和模型结果不在这里配置，保存后的版本会随任务追溯。</p></div></article>
              </aside>
            </div>
          </div>
        </main>
        <div class="action-bar operations-save-dock"><div class="action-bar-inner"><div class="action-bar-hint"><span class="status-dot" :class="{dirty}"></span>{{ dirty ? '存在未保存修改' : '当前页面与服务端配置一致' }}</div><el-button type="primary" @click="saveConfig" :loading="saving" :disabled="loading || importing || !dirty"><el-icon><Check /></el-icon>保存配置</el-button></div></div>
      </div>
    `,
  };
}

// 导出供 HTML 使用
window.createOperationsConfigApp = createOperationsConfigApp;
