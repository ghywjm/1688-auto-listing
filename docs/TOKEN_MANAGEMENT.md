# 1688 Token自动刷新与多店铺管理

## 功能概述

本系统实现了1688开放平台的OAuth token自动刷新机制和多店铺账号管理，支持：

1. **多店铺管理**：支持同时管理多个1688店铺的授权凭证
2. **Token自动刷新**：access_token每2小时自动检查并提前刷新（在过期前2小时触发）
3. **手动刷新**：支持通过前端手动刷新指定店铺的token
4. **店铺切换**：前端可以选择使用哪个店铺进行操作
5. **OAuth回调处理**：提供授权回调页面，简化授权流程

## 架构设计

```
┌─────────────────────────────────────────────────────┐
│          Web Frontend (docs/ui-preview/shops.html)  │
│  - 店铺列表展示                                        │
│  - 添加/删除/启用/禁用店铺                              │
│  - 手动刷新token                                      │
│  - Token状态实时显示                                   │
└─────────────────────────────────────────────────────┘
                          ↓ HTTP API
┌─────────────────────────────────────────────────────┐
│          FastAPI Routes                              │
│  - /api/v2/shops (GET/POST)                         │
│  - /api/v2/shops/{shop_id} (GET/DELETE)             │
│  - /api/v2/shops/{shop_id}/refresh (POST)           │
│  - /api/v2/shops/{shop_id}/active (PATCH)           │
│  - /callback (OAuth回调)                             │
└─────────────────────────────────────────────────────┘
                          ↓
┌─────────────────────────────────────────────────────┐
│          ShopCredentialManager                       │
│  - get_credential(shop_id)                          │
│  - add_credential(...)                              │
│  - refresh_access_token(shop_id)                    │
│  - list_all_credentials()                           │
└─────────────────────────────────────────────────────┘
                          ↓
┌─────────────────────────────────────────────────────┐
│          ShopCredentialRepository (SQLite)           │
│  - data/shop_credentials.db                         │
│  - 持久化存储所有店铺凭证                               │
└─────────────────────────────────────────────────────┘

┌─────────────────────────────────────────────────────┐
│          TokenRefreshService (后台线程)               │
│  - 每2小时自动检查所有店铺                              │
│  - 提前2小时刷新即将过期的access_token                  │
│  - 异常重试机制                                        │
└─────────────────────────────────────────────────────┘
```

## 核心组件

### 1. ShopCredential（领域模型）

```python
class ShopCredential(BaseModel):
    shop_id: str              # 店铺唯一标识
    shop_name: str            # 店铺名称
    member_id: str            # 1688会员ID
    app_key: str              # 应用Key
    app_secret: SecretStr     # 应用密钥
    access_token: SecretStr   # 访问令牌（10小时有效）
    refresh_token: SecretStr  # 刷新令牌（6个月有效）
    access_token_expires_at: datetime
    refresh_token_expires_at: datetime
    is_active: bool           # 是否启用
    created_at: datetime
    updated_at: datetime
    last_refresh_at: datetime | None
```

### 2. ShopCredentialRepository（存储层）

SQLite数据库存储，位置：`data/shop_credentials.db`

表结构：
```sql
CREATE TABLE shop_credentials (
    shop_id TEXT PRIMARY KEY,
    shop_name TEXT NOT NULL,
    member_id TEXT NOT NULL,
    app_key TEXT NOT NULL,
    app_secret TEXT NOT NULL,
    access_token TEXT NOT NULL,
    refresh_token TEXT NOT NULL,
    access_token_expires_at TEXT NOT NULL,
    refresh_token_expires_at TEXT NOT NULL,
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    last_refresh_at TEXT
);
```

### 3. ShopCredentialManager（业务逻辑层）

核心方法：
- `add_credential()`: 添加新店铺凭证
- `get_credential(shop_id)`: 获取指定店铺凭证
- `refresh_access_token(shop_id)`: 刷新access_token
- `list_all_credentials()`: 列出所有店铺
- `delete_credential(shop_id)`: 删除店铺
- `set_active(shop_id, is_active)`: 启用/禁用店铺

### 4. TokenRefreshService（后台定时任务）

- 启动时创建独立的后台线程
- 每2小时检查一次所有启用的店铺
- 如果access_token在2小时内过期，自动调用刷新API
- 应用关闭时优雅停止

### 5. Web API

#### GET /api/v2/shops
列出所有店铺

响应示例：
```json
{
  "shops": [
    {
      "shop_id": "shop001",
      "shop_name": "测试店铺",
      "member_id": "b2b-123456",
      "app_key": "82360075",
      "access_token_expires_at": "2026-08-18T18:00:00Z",
      "refresh_token_expires_at": "2027-02-18T10:00:00Z",
      "is_active": true,
      "created_at": "2026-08-18T10:00:00Z",
      "updated_at": "2026-08-18T10:00:00Z",
      "last_refresh_at": null
    }
  ],
  "total": 1
}
```

#### POST /api/v2/shops
添加新店铺

请求体：
```json
{
  "shop_id": "shop001",
  "shop_name": "测试店铺",
  "app_key": "82360075",
  "app_secret": "your_secret",
  "oauth_response": {
    "access_token": "xxx",
    "refresh_token": "xxx",
    "expires_in": "36000",
    "memberId": "b2b-123456",
    "refresh_token_timeout": "20270218100000+0800"
  }
}
```

#### POST /api/v2/shops/{shop_id}/refresh
手动刷新token

#### PATCH /api/v2/shops/{shop_id}/active?is_active=true
启用/禁用店铺

#### DELETE /api/v2/shops/{shop_id}
删除店铺

#### GET /callback?code=xxx
OAuth授权回调页面

## 1688 OAuth授权流程

### 步骤1：用户授权

访问1688授权页面（需要替换YOUR_APP_KEY）：
```
https://auth.1688.com/oauth/authorize?client_id=YOUR_APP_KEY&site=1688&redirect_uri=https://binle.asia/callback&state=optional_state
```

用户登录并确认授权后，会跳转到：
```
https://binle.asia/callback?code=AUTHORIZATION_CODE
```

### 步骤2：换取Token

使用授权码换取access_token和refresh_token：

**注意：此步骤已经在前端自动完成，你只需要：**
1. 在1688开放平台完成授权
2. 复制授权后返回的code
3. 在前端"添加新店铺"表单中填写店铺信息和OAuth响应JSON

后端会自动：
- 使用code调用1688的getToken接口
- 解析expires_in（秒）转换为过期时间
- 解析refresh_token_timeout（格式：20270218100000+0800）
- 存储到数据库

### Token时效说明

- **access_token**: 有效期10小时（36000秒）
  - 系统会在过期前2小时自动刷新
  - 也可以手动刷新
  
- **refresh_token**: 有效期6个月
  - 用于刷新access_token
  - 如果refresh_token过期，需要重新授权

## 使用指南

### 1. 添加第一个店铺

1. 在1688开放平台获取你的App Key和App Secret
2. 访问授权URL（替换YOUR_APP_KEY）：
   ```
   https://auth.1688.com/oauth/authorize?client_id=YOUR_APP_KEY&site=1688&redirect_uri=https://binle.asia/callback
   ```
3. 登录1688账号并授权
4. 复制返回的授权码（code）
5. 打开前端页面：http://localhost:4060/docs/ui-preview/shops.html
6. 点击"添加新店铺"
7. 填写表单：
   - 店铺ID：自定义（如：shop001）
   - 店铺名称：便于识别（如：测试店铺）
   - App Key：你的应用Key
   - App Secret：你的应用密钥
   - OAuth响应JSON：从1688授权回调页面复制完整JSON
8. 提交

### 2. 查看店铺列表

- 访问：http://localhost:4060/docs/ui-preview/shops.html
- 显示所有店铺及其token状态
- 绿色"Token有效"：access_token正常
- 黄色"剩余X小时"：access_token即将过期（<2小时）
- 红色"Token已过期"：需要刷新

### 3. 手动刷新Token

点击店铺卡片上的"刷新Token"按钮

### 4. 启用/禁用店铺

点击"启用"/"禁用"按钮
- 禁用的店铺不会自动刷新token
- 禁用的店铺API调用会返回错误

### 5. 删除店铺

点击"删除"按钮，确认后永久删除

## 自动刷新机制

TokenRefreshService在后台运行：

1. **启动时机**：应用启动时自动启动
2. **检查间隔**：每2小时检查一次
3. **刷新条件**：access_token在2小时内过期
4. **刷新逻辑**：
   ```python
   if now + timedelta(hours=2) >= access_token_expires_at:
       refresh_access_token(shop_id)
   ```
5. **错误处理**：
   - 刷新失败会记录日志
   - 不影响其他店铺的刷新
   - refresh_token过期需要人工重新授权

## 集成到现有工作流

### 修改Alibaba1688Client

如果需要支持多店铺切换，可以这样修改：

```python
# 方式1：每次创建时指定shop_id
def build_alibaba_client(settings: Settings, http_client: httpx.Client, shop_id: str):
    shop_credential_manager = build_shop_credential_manager(...)
    credential = shop_credential_manager.get_credential(shop_id)
    
    return Alibaba1688Client(
        app_key=credential.app_key,
        app_secret=credential.app_secret.get_secret_value(),
        access_token=credential.access_token.get_secret_value(),
        http_client=http_client,
    )

# 方式2：动态获取token
class DynamicAlibaba1688Client(Alibaba1688Client):
    def __init__(self, shop_credential_manager, shop_id, ...):
        self._manager = shop_credential_manager
        self._shop_id = shop_id
        
    def _get_access_token(self):
        credential = self._manager.get_credential(self._shop_id)
        return credential.access_token.get_secret_value()
```

## 安全考虑

1. **密钥存储**：app_secret、access_token、refresh_token使用SecretStr包装
2. **API认证**：所有API端点都需要X-API-Key认证
3. **数据库权限**：shop_credentials.db应设置适当的文件权限
4. **HTTPS**：生产环境必须使用HTTPS
5. **回调域名**：确保redirect_uri与1688开放平台配置一致

## 故障排查

### Token刷新失败

1. 检查refresh_token是否过期（6个月）
2. 检查网络连接到1688 API
3. 检查app_key和app_secret是否正确
4. 查看后端日志：`logs/auto_listing.log`

### 无法添加店铺

1. 确认OAuth响应JSON格式正确
2. 确认code未过期（2分钟有效期）
3. 确认redirect_uri与授权时一致

### 自动刷新不工作

1. 检查TokenRefreshService是否启动：查看启动日志
2. 检查店铺is_active状态
3. 检查access_token是否真的在2小时内过期

## 未来扩展

1. **账号轮换策略**：
   - 轮询（Round-robin）
   - 加权（Weighted）
   - 最少使用（Least-used）
   
2. **限流感知**：
   - 追踪每个店铺的API调用次数
   - 接近限流时自动切换到其他店铺

3. **健康检查**：
   - 定期验证token是否真的有效
   - 自动禁用异常店铺

4. **通知机制**：
   - refresh_token即将过期时发送通知
   - 刷新失败时发送告警

## 文件清单

**后端代码：**
- `src/auto_listing/domain/shop_credential.py` - 领域模型
- `src/auto_listing/storage/shop_credential_repository.py` - SQLite存储
- `src/auto_listing/services/shop_credential_manager.py` - 业务逻辑
- `src/auto_listing/services/token_refresh_service.py` - 后台刷新服务
- `src/auto_listing/web/shop_routes.py` - 店铺管理API
- `src/auto_listing/web/oauth_routes.py` - OAuth回调处理
- `src/auto_listing/app.py` - 应用启动（已集成）
- `src/auto_listing/web/server.py` - 路由注册（已集成）

**前端代码：**
- `docs/ui-preview/shops.html` - 店铺管理页面
- `docs/ui-preview/shops.app.js` - 前端逻辑

**数据存储：**
- `data/shop_credentials.db` - SQLite数据库（运行时自动创建）

## 测试清单

- [ ] 添加店铺成功
- [ ] 店铺列表显示正确
- [ ] 手动刷新token成功
- [ ] 自动刷新服务正常运行（等待2小时或修改检查间隔测试）
- [ ] 启用/禁用店铺功能
- [ ] 删除店铺功能
- [ ] OAuth回调页面显示正确
- [ ] Token过期状态显示正确
- [ ] API认证正常工作

---

**注意**：本功能已完成代码实现，但**需要重启后端服务**才能生效。请在确认代码无误后执行：
```bash
# 停止当前服务
# 重新启动
python -m auto_listing.app server
```
