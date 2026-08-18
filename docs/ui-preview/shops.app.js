// 店铺管理前端应用
(function() {
  'use strict';

  let shops = [];

  // ========== 初始化 ==========
  document.addEventListener('DOMContentLoaded', () => {
    initSidebar('shops');
    loadShops();
    bindEvents();
  });

  // ========== 事件绑定 ==========
  function bindEvents() {
    document.getElementById('add-shop-form').addEventListener('submit', handleAddShop);
  }

  // ========== API调用 ==========
  async function loadShops() {
    try {
      const response = await fetch(`${API_CONFIG.baseURL}/api/v2/shops`, {
        headers: { 'X-API-Key': API_CONFIG.apiKey }
      });

      if (!response.ok) {
        throw new Error(`加载失败: ${response.statusText}`);
      }

      const data = await response.json();
      shops = data.shops || [];
      renderShops();
    } catch (error) {
      showError(`加载店铺列表失败: ${error.message}`);
      document.getElementById('shop-list-container').innerHTML =
        '<div class="error-message">加载失败，请检查后端服务是否运行</div>';
    }
  }

  async function handleAddShop(event) {
    event.preventDefault();

    const formData = new FormData(event.target);
    const data = {
      shop_id: formData.get('shop_id'),
      shop_name: formData.get('shop_name'),
      app_key: formData.get('app_key'),
      app_secret: formData.get('app_secret'),
    };

    // 解析OAuth JSON
    try {
      data.oauth_response = JSON.parse(formData.get('oauth_response'));
    } catch (error) {
      showError('OAuth响应JSON格式不正确，请检查');
      return;
    }

    try {
      const response = await fetch(`${API_CONFIG.baseURL}/api/v2/shops`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'X-API-Key': API_CONFIG.apiKey
        },
        body: JSON.stringify(data)
      });

      if (!response.ok) {
        const errorData = await response.json();
        throw new Error(errorData.detail || response.statusText);
      }

      showSuccess('店铺添加成功');
      event.target.reset();
      loadShops();
    } catch (error) {
      showError(`添加店铺失败: ${error.message}`);
    }
  }

  async function refreshShopToken(shopId) {
    if (!confirm(`确定要刷新店铺 ${shopId} 的token吗？`)) {
      return;
    }

    try {
      const response = await fetch(
        `${API_CONFIG.baseURL}/api/v2/shops/${shopId}/refresh`,
        {
          method: 'POST',
          headers: { 'X-API-Key': API_CONFIG.apiKey }
        }
      );

      if (!response.ok) {
        const errorData = await response.json();
        throw new Error(errorData.detail || response.statusText);
      }

      showSuccess('Token刷新成功');
      loadShops();
    } catch (error) {
      showError(`刷新Token失败: ${error.message}`);
    }
  }

  async function toggleShopActive(shopId, currentStatus) {
    const action = currentStatus ? '禁用' : '启用';
    if (!confirm(`确定要${action}此店铺吗？`)) {
      return;
    }

    try {
      const response = await fetch(
        `${API_CONFIG.baseURL}/api/v2/shops/${shopId}/active?is_active=${!currentStatus}`,
        {
          method: 'PATCH',
          headers: { 'X-API-Key': API_CONFIG.apiKey }
        }
      );

      if (!response.ok) {
        const errorData = await response.json();
        throw new Error(errorData.detail || response.statusText);
      }

      showSuccess(`店铺已${action}`);
      loadShops();
    } catch (error) {
      showError(`${action}店铺失败: ${error.message}`);
    }
  }

  async function deleteShop(shopId, shopName) {
    if (!confirm(`确定要删除店铺 "${shopName}" 吗？此操作不可恢复！`)) {
      return;
    }

    try {
      const response = await fetch(
        `${API_CONFIG.baseURL}/api/v2/shops/${shopId}`,
        {
          method: 'DELETE',
          headers: { 'X-API-Key': API_CONFIG.apiKey }
        }
      );

      if (!response.ok) {
        const errorData = await response.json();
        throw new Error(errorData.detail || response.statusText);
      }

      showSuccess('店铺已删除');
      loadShops();
    } catch (error) {
      showError(`删除店铺失败: ${error.message}`);
    }
  }

  // ========== 渲染 ==========
  function renderShops() {
    const container = document.getElementById('shop-list-container');

    if (shops.length === 0) {
      container.innerHTML = `
        <div class="empty-state">
          <h3>暂无店铺</h3>
          <p>点击上方"添加新店铺"开始配置</p>
        </div>
      `;
      return;
    }

    const html = `
      <div class="shop-grid">
        ${shops.map(shop => renderShopCard(shop)).join('')}
      </div>
    `;

    container.innerHTML = html;

    // 绑定按钮事件
    shops.forEach(shop => {
      const card = document.querySelector(`[data-shop-id="${shop.shop_id}"]`);

      card.querySelector('.btn-refresh')
        ?.addEventListener('click', () => refreshShopToken(shop.shop_id));

      card.querySelector('.btn-toggle')
        ?.addEventListener('click', () => toggleShopActive(shop.shop_id, shop.is_active));

      card.querySelector('.btn-delete')
        ?.addEventListener('click', () => deleteShop(shop.shop_id, shop.shop_name));
    });
  }

  function renderShopCard(shop) {
    const now = new Date();
    const accessExpires = new Date(shop.access_token_expires_at);
    const refreshExpires = new Date(shop.refresh_token_expires_at);

    // 计算剩余时间
    const accessHoursLeft = Math.floor((accessExpires - now) / (1000 * 60 * 60));
    const refreshDaysLeft = Math.floor((refreshExpires - now) / (1000 * 60 * 60 * 24));

    // 判断状态
    let tokenStatus = 'active';
    let tokenText = 'Token有效';

    if (accessHoursLeft < 0) {
      tokenStatus = 'expired';
      tokenText = 'Token已过期';
    } else if (accessHoursLeft < 2) {
      tokenStatus = 'expiring';
      tokenText = `剩余${accessHoursLeft}小时`;
    } else {
      tokenText = `剩余${accessHoursLeft}小时`;
    }

    return `
      <div class="shop-card ${shop.is_active ? '' : 'inactive'}" data-shop-id="${shop.shop_id}">
        <div class="shop-info">
          <div class="shop-name">
            ${escapeHtml(shop.shop_name)}
            <span class="status-badge ${shop.is_active ? 'status-active' : 'status-inactive'}">
              ${shop.is_active ? '启用' : '禁用'}
            </span>
            <span class="status-badge status-${tokenStatus}">
              ${tokenText}
            </span>
          </div>
          <div class="shop-meta">
            <span>ID: ${escapeHtml(shop.shop_id)}</span>
            <span>会员ID: ${escapeHtml(shop.member_id)}</span>
            <span>AppKey: ${escapeHtml(shop.app_key)}</span>
          </div>
          <div class="shop-meta" style="margin-top: 0.5rem; font-size: 0.8rem;">
            <span>Access过期: ${formatDateTime(shop.access_token_expires_at)}</span>
            <span>Refresh过期: ${formatDate(shop.refresh_token_expires_at)} (剩余${refreshDaysLeft}天)</span>
          </div>
          ${shop.last_refresh_at ? `
            <div class="shop-meta" style="margin-top: 0.25rem; font-size: 0.8rem;">
              <span>最后刷新: ${formatDateTime(shop.last_refresh_at)}</span>
            </div>
          ` : ''}
        </div>
        <div class="shop-actions">
          <button class="btn btn-primary btn-refresh">刷新Token</button>
          <button class="btn btn-secondary btn-toggle">
            ${shop.is_active ? '禁用' : '启用'}
          </button>
          <button class="btn btn-danger btn-delete">删除</button>
        </div>
      </div>
    `;
  }

  // ========== 工具函数 ==========
  function showMessage(message, type) {
    const area = document.getElementById('message-area');
    const className = type === 'error' ? 'error-message' : 'success-message';

    area.innerHTML = `<div class="${className}">${escapeHtml(message)}</div>`;

    setTimeout(() => {
      area.innerHTML = '';
    }, 5000);
  }

  function showError(message) {
    showMessage(message, 'error');
  }

  function showSuccess(message) {
    showMessage(message, 'success');
  }

  function escapeHtml(text) {
    const div = document.createElement('div');
    div.textContent = text;
    return div.innerHTML;
  }

  function formatDateTime(isoString) {
    const date = new Date(isoString);
    return date.toLocaleString('zh-CN', {
      year: 'numeric',
      month: '2-digit',
      day: '2-digit',
      hour: '2-digit',
      minute: '2-digit'
    });
  }

  function formatDate(isoString) {
    const date = new Date(isoString);
    return date.toLocaleDateString('zh-CN', {
      year: 'numeric',
      month: '2-digit',
      day: '2-digit'
    });
  }

  function initSidebar(activePage) {
    if (typeof renderSidebar === 'function') {
      renderSidebar(activePage);
    }
  }

  // 暴露全局方法供调试使用
  window.ShopsApp = {
    loadShops,
    refreshShopToken,
    toggleShopActive,
    deleteShop
  };
})();
