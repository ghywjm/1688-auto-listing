// 正式店铺管理页：只向后端提交长效令牌，不读取或存储 Access Token。

const { ref, reactive, onMounted } = Vue;

function createShopsApp() {
  return {
    components: { AppSidebar: window.AppSidebar },
    setup() {
      const loading = ref(false);
      const saving = ref(false);
      const refreshing = ref('');
      const shops = ref([]);
      const dialogVisible = ref(false);
      const form = reactive({ shopId: '', shopName: '', refreshToken: '' });

      const statusMeta = {
        valid: { label: '授权有效', type: 'success' },
        refresh_required: { label: '待自动刷新', type: 'warning' },
        reauthorization_required: { label: '需重新授权', type: 'danger' },
        disabled: { label: '已禁用', type: 'info' },
      };

      function statusOf(shop) {
        return statusMeta[shop.authorization_status] || { label: '未知', type: 'info' };
      }

      function formatTime(value) {
        if (!value) return '—';
        const date = new Date(value);
        return Number.isNaN(date.getTime()) ? value : date.toLocaleString('zh-CN', { hour12: false });
      }

      async function loadShops() {
        loading.value = true;
        try {
          const result = await window.API.listShops({ activeOnly: false });
          shops.value = result.shops || [];
        } catch (error) {
          ElementPlus.ElMessage.error(`加载店铺失败：${error.message}`);
        } finally {
          loading.value = false;
        }
      }

      function openImport(shop = null) {
        form.shopId = shop?.shop_id || '';
        form.shopName = shop?.shop_name || '';
        form.refreshToken = '';
        dialogVisible.value = true;
      }

      async function submitImport() {
        if (!form.shopId.trim() || !form.shopName.trim() || !form.refreshToken.trim()) {
          ElementPlus.ElMessage.warning('请完整填写店铺ID、名称和长效令牌');
          return;
        }
        saving.value = true;
        try {
          await window.API.importShopRefreshToken({
            shopId: form.shopId.trim(),
            shopName: form.shopName.trim(),
            refreshToken: form.refreshToken.trim(),
          });
          form.refreshToken = '';
          dialogVisible.value = false;
          await loadShops();
          ElementPlus.ElMessage.success('长效令牌验证成功，店铺已可用');
        } catch (error) {
          ElementPlus.ElMessage.error(`导入失败：${error.message}`);
        } finally {
          saving.value = false;
        }
      }

      async function refreshToken(shop) {
        refreshing.value = shop.shop_id;
        try {
          await window.API.refreshShopToken(shop.shop_id);
          await loadShops();
          ElementPlus.ElMessage.success(`${shop.shop_name} Token 已刷新`);
        } catch (error) {
          ElementPlus.ElMessage.error(`刷新失败：${error.message}`);
        } finally {
          refreshing.value = '';
        }
      }

      async function toggleActive(shop) {
        try {
          await window.API.setShopActive(shop.shop_id, !shop.is_active);
          await loadShops();
        } catch (error) {
          ElementPlus.ElMessage.error(`更新店铺状态失败：${error.message}`);
        }
      }

      onMounted(loadShops);

      return {
        loading,
        saving,
        refreshing,
        shops,
        dialogVisible,
        form,
        statusOf,
        formatTime,
        loadShops,
        openImport,
        submitImport,
        refreshToken,
        toggleActive,
      };
    },
    template: `
      <div class="app-shell">
        <app-sidebar active="shops" />
        <div class="main-area">
          <div class="container">
            <div class="page-title">店铺管理</div>
            <div class="page-sub" style="margin-bottom:20px">
              每家店铺保留自己的长效令牌；创建任务时选定店铺，后续运费模板、相册和发布都使用该店铺授权。
            </div>
            <div style="display:flex;gap:10px;margin-bottom:16px">
              <el-button type="primary" @click="openImport()"><el-icon><Plus /></el-icon>导入长效令牌</el-button>
              <el-button :loading="loading" @click="loadShops"><el-icon><Refresh /></el-icon>刷新列表</el-button>
            </div>

            <el-card shadow="never" v-loading="loading">
              <el-table :data="shops" style="width:100%">
                <el-table-column prop="shop_name" label="店铺名称" min-width="180" />
                <el-table-column prop="shop_id" label="店铺ID" min-width="180" />
                <el-table-column label="授权状态" width="140">
                  <template #default="scope">
                    <el-tag :type="statusOf(scope.row).type">{{ statusOf(scope.row).label }}</el-tag>
                  </template>
                </el-table-column>
                <el-table-column label="Access Token 过期" min-width="190">
                  <template #default="scope">{{ formatTime(scope.row.access_token_expires_at) }}</template>
                </el-table-column>
                <el-table-column label="长效令牌过期" min-width="190">
                  <template #default="scope">{{ formatTime(scope.row.refresh_token_expires_at) }}</template>
                </el-table-column>
                <el-table-column label="操作" width="300" fixed="right">
                  <template #default="scope">
                    <el-button size="small" @click="refreshToken(scope.row)" :loading="refreshing === scope.row.shop_id">刷新Token</el-button>
                    <el-button size="small" @click="openImport(scope.row)">更换长效令牌</el-button>
                    <el-button size="small" :type="scope.row.is_active ? 'danger' : 'success'" plain @click="toggleActive(scope.row)">
                      {{ scope.row.is_active ? '禁用' : '启用' }}
                    </el-button>
                  </template>
                </el-table-column>
              </el-table>
              <el-empty v-if="!loading && shops.length === 0" description="尚未导入店铺" />
            </el-card>
          </div>
        </div>

        <el-dialog v-model="dialogVisible" title="导入店铺长效令牌" width="520px" :close-on-click-modal="false">
          <el-alert type="info" :closable="false" style="margin-bottom:16px" title="令牌仅发送到项目后端，不会保存在浏览器。" />
          <el-form label-position="top">
            <el-form-item label="店铺ID" required><el-input v-model="form.shopId" placeholder="例如 shop-a" /></el-form-item>
            <el-form-item label="店铺名称" required><el-input v-model="form.shopName" placeholder="用于前端识别" /></el-form-item>
            <el-form-item label="长效令牌 refresh_token" required>
              <el-input v-model="form.refreshToken" type="password" show-password autocomplete="new-password" />
            </el-form-item>
          </el-form>
          <template #footer>
            <el-button @click="dialogVisible = false">取消</el-button>
            <el-button type="primary" :loading="saving" @click="submitImport">验证并保存</el-button>
          </template>
        </el-dialog>
      </div>
    `,
  };
}

window.createShopsApp = createShopsApp;
