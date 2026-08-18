/**
 * 店铺选择器组件
 * 用于所有需要选择店铺的页面
 */

const ShopSelector = {
  template: `
    <div class="shop-selector-container">
      <div class="shop-selector-label">当前店铺：</div>
      <el-select
        v-model="currentShopId"
        placeholder="选择店铺"
        size="small"
        @change="handleShopChange"
        style="width: 240px;"
      >
        <el-option
          v-for="shop in shops"
          :key="shop.shop_id"
          :label="shop.shop_name"
          :value="shop.shop_id"
          :disabled="!shop.is_active"
        >
          <div style="display: flex; align-items: center; justify-content: space-between;">
            <span>{{ shop.shop_name }}</span>
            <el-tag v-if="!shop.is_active" type="info" size="small">已禁用</el-tag>
            <el-tag v-else-if="isTokenExpiringSoon(shop)" type="warning" size="small">即将过期</el-tag>
            <el-tag v-else type="success" size="small">正常</el-tag>
          </div>
        </el-option>
      </el-select>
      <a href="shops.html" class="shop-manage-link" target="_blank">
        <el-icon><Setting /></el-icon>
        管理店铺
      </a>
    </div>
  `,

  props: {
    modelValue: String,  // v-model绑定的shop_id
  },

  emits: ['update:modelValue', 'change'],

  setup(props, { emit }) {
    const { ref, onMounted } = Vue;

    const shops = ref([]);
    const currentShopId = ref(props.modelValue || '');
    const loading = ref(false);

    // 从localStorage获取上次选择的店铺
    function loadSavedShopId() {
      const saved = localStorage.getItem('selectedShopId');
      if (saved && !props.modelValue) {
        currentShopId.value = saved;
      }
    }

    // 保存店铺选择到localStorage
    function saveShopId(shopId) {
      localStorage.setItem('selectedShopId', shopId);
    }

    // 检查token是否即将过期（2小时内）
    function isTokenExpiringSoon(shop) {
      const expiresAt = new Date(shop.access_token_expires_at);
      const now = new Date();
      const hoursLeft = (expiresAt - now) / (1000 * 60 * 60);
      return hoursLeft < 2 && hoursLeft > 0;
    }

    // 加载店铺列表
    async function loadShops() {
      loading.value = true;
      try {
        const response = await fetch(`${window.API_BASE_URL}/api/v2/shops`, {
          headers: {
            'X-API-Key': window.API_KEY,
          },
        });

        if (!response.ok) {
          throw new Error(`HTTP ${response.status}`);
        }

        const data = await response.json();
        shops.value = data.shops || [];

        // 如果没有选择店铺，自动选择第一个启用的店铺
        if (!currentShopId.value && shops.value.length > 0) {
          const firstActive = shops.value.find(s => s.is_active);
          if (firstActive) {
            currentShopId.value = firstActive.shop_id;
            handleShopChange(currentShopId.value);
          }
        }

        // 如果当前选择的店铺已被禁用，切换到第一个启用的店铺
        if (currentShopId.value) {
          const currentShop = shops.value.find(s => s.shop_id === currentShopId.value);
          if (currentShop && !currentShop.is_active) {
            const firstActive = shops.value.find(s => s.is_active);
            if (firstActive) {
              currentShopId.value = firstActive.shop_id;
              handleShopChange(currentShopId.value);
            }
          }
        }
      } catch (error) {
        console.error('加载店铺列表失败:', error);
        ElementPlus.ElMessage.error('加载店铺列表失败');
      } finally {
        loading.value = false;
      }
    }

    // 店铺切换处理
    function handleShopChange(shopId) {
      saveShopId(shopId);
      emit('update:modelValue', shopId);
      emit('change', shopId);
    }

    onMounted(() => {
      loadSavedShopId();
      loadShops();
    });

    return {
      shops,
      currentShopId,
      loading,
      handleShopChange,
      isTokenExpiringSoon,
    };
  },
};

// 添加样式
const style = document.createElement('style');
style.textContent = `
  .shop-selector-container {
    display: flex;
    align-items: center;
    gap: 12px;
    padding: 12px 16px;
    background: var(--surface-1, #1E293B);
    border-bottom: 1px solid var(--border, #334155);
    position: sticky;
    top: 0;
    z-index: 100;
  }

  .shop-selector-label {
    font-size: 13px;
    font-weight: 500;
    color: var(--fg, #F8FAFC);
  }

  .shop-manage-link {
    display: flex;
    align-items: center;
    gap: 4px;
    font-size: 12px;
    color: var(--s-cyan, #22D3EE);
    text-decoration: none;
    margin-left: auto;
  }

  .shop-manage-link:hover {
    color: var(--s-cyan-hover, #06B6D4);
  }
`;
document.head.appendChild(style);
