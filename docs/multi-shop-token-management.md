# 1688多店铺Token管理配置说明

## 概述

本系统支持管理多个1688店铺的授权凭证，并提供以下功能：

1. **多店铺管理**：同时配置多个1688店铺账号
2. **自动Token刷新**：后台定时检查并刷新即将过期的access_token（提前2小时）
3. **前端店铺选择**：用户可以在前端界面选择要使用的店铺
4. **手动刷新支持**：支持手动触发token刷新或更新凭证

## 数据存储

店铺凭证存储在SQLite数据库中：

```
data/shop_credentials.db
```

表结构：`shop_credentials`

| 字段 | 类型 | 说明 |
|------|------|------|
| shop_id | TEXT PRIMARY KEY | 店铺唯一标识（自定义） |
| shop_name | TEXT | 店铺名称 |
| member_id | TEXT | 1688会员ID |
| app_key | TEXT | 应用Key |
| app_secret | TEXT | 应用密钥（加密存储） |
| access_token | TEXT | 访问令牌（加密存储） |
| refresh_token | TEXT | 刷新令牌（加密存储） |
| access_token_expires_at | TEXT | 访问令牌过期时间 |
| refresh_token_expires_at | TEXT | 刷新令牌过期时间 |
| is_active | INTEGER | 是否启用 |
| created_at | TEXT | 创建时间 |
| updated_at | TEXT | 更新时间 |
| last_refresh_at | TEXT | 最后刷新时间 |

## 首次配置流程

### 1. 获取OAuth授权

在1688开放平台完成OAuth2.0授权流程：

1. 访问授权页面：
```
https://auth.1688.com/oauth/authorize?client_id=YOUR_APP_KEY&site=1688&redirect_uri=https://binle.asia/callback&state=YOUR_STATE
```

2. 用户登录并授权后，会跳转到回调地址，携带code参数：
```
https://binle.asia/callback?code=AUTHORIZATION_CODE&state=YOUR_STATE
```

3. 使用code换取token（注意：必须使用POST + HTTPS）：
```bash
curl -X POST "https://gw.open.1688.com/openapi/http/1/system.oauth2/getToken/YOUR_APP_KEY" \
  -d "grant_type=authorization_code" \
  -d "need_refresh_token=true" \
  -d "client_id=YOUR_APP_KEY" \
  -d "client_secret=YOUR_APP_SECRET" \
  -d "redirect_uri=https://binle.asia/callback" \
  -d "code=AUTHORIZATION_CODE"
```

4. 响应示例：
```json
{
  "aliId": "8888888888",
  "resource_owner": "店铺登录名",
  "memberId": "会员ID",
  "expires_in": "36000",
  "refresh_token": "479f9564-1049-456e-ab62-29d3e82277d9",
  "refresh_token_timeout": "20260820120000+0800",
  "access_token": "f14da3b8-b0b1-4f73-a5de-9bed637e0188"
}
```

### 2. 通过API添加店铺

使用前端界面（http://localhost:4060/shops.html）或API添加店铺：

```bash
curl -X POST "http://localhost:4060/api/v2/shops" \
  -H "Content-Type: application/json" \
  -H "X-API-Key: 147258" \
  -d '{
    "shop_id": "shop001",
    "shop_name": "测试店铺",
    "app_key": "YOUR_APP_KEY",
    "app_secret": "YOUR_APP_SECRET",
    "oauth_response": {
      "access_token": "f14da3b8-b0b1-4f73-a5de-9bed637e0188",
      "refresh_token": "479f9564-1049-456e-ab62-29d3e82277d9",
      "expires_in": "36000",
      "memberId": "会员ID",
      "refresh_token_timeout": "20260820120000+0800"
    }
  }'
```

## API接口

### 店铺管理

#### 1. 列出所有店铺
```
GET /api/v2/shops?active_only=true
```

#### 2. 获取店铺详情
```
GET /api/v2/shops/{shop_id}
```

#### 3. 添加店铺
```
POST /api/v2/shops
Content-Type: application/json

{
  "shop_id": "shop001",
  "shop_name": "店铺名称",
  "app_key": "应用Key",
  "app_secret": "应用密钥",
  "oauth_response": { ... }
}
```

#### 4. 更新店铺（手动更换refresh_token）
```
PUT /api/v2/shops/{shop_id}
Content-Type: application/json

{
  "oauth_response": { ... }
}
```

#### 5. 删除店铺
```
DELETE /api/v2/shops/{shop_id}
```

#### 6. 启用/禁用店铺
```
PATCH /api/v2/shops/{shop_id}/active?is_active=true
```

### Token管理

#### 7. 手动刷新单个店铺token
```
POST /api/v2/shops/{shop_id}/refresh
```

#### 8. 批量刷新所有店铺token
```
POST /api/v2/shops/refresh-all
```

## 使用方式

### 前端选择店铺

访问 http://localhost:4060/shops.html 进行店铺管理。

在创建任务时，用户可以选择要使用的店铺。

### 后端代码集成

```python
from auto_listing.services.shop_credential_manager import ShopCredentialManager
from auto_listing.adapters.alibaba1688_client_factory import Alibaba1688ClientFactory

# 初始化（在FastAPI应用启动时）
credential_manager = build_shop_credential_manager(
    database_path="data/shop_credentials.db",
    http_client=httpx.Client()
)

client_factory = Alibaba1688ClientFactory(credential_manager, http_client)

# 使用（在业务代码中）
# 方式1：指定shop_id
client = client_factory.create_client("shop001")
response = client.get_cat_id_by_name("女装")

# 方式2：使用默认店铺（第一个启用的）
client = client_factory.create_default_client()
if client:
    response = client.upload_image(image_path)
```

## 自动刷新机制

后台定时任务每2小时检查一次所有店铺的token状态：

- **触发条件**：access_token剩余有效期 < 2小时
- **刷新逻辑**：调用1688 OAuth API使用refresh_token换取新的access_token
- **失败处理**：
  - refresh_token有效：自动重试
  - refresh_token过期：记录错误，等待运维手动重新授权

## Token过期处理

### Access Token过期（10小时）
- 自动刷新：提前2小时自动刷新，用户无感知
- 手动刷新：通过API `/api/v2/shops/{shop_id}/refresh` 触发

### Refresh Token过期（6个月）
需要运维手动重新授权：

1. 在1688开放平台重新完成OAuth授权流程
2. 获取新的access_token和refresh_token
3. 通过API更新店铺凭证：
```bash
curl -X PUT "http://localhost:4060/api/v2/shops/shop001" \
  -H "Content-Type: application/json" \
  -H "X-API-Key: 147258" \
  -d '{
    "oauth_response": {
      "access_token": "新的token",
      "refresh_token": "新的refresh_token",
      "expires_in": "36000",
      "refresh_token_timeout": "20270220120000+0800"
    }
  }'
```

## 注意事项

1. **HTTPS要求**：getToken接口必须使用HTTPS + POST
2. **回调地址一致性**：授权时的redirect_uri必须与app注册时配置的一致
3. **code有效期**：临时授权码有效期仅2分钟，换取token后立即失效
4. **签名规则**：getToken接口不需要签名，但API调用需要按规则签名
5. **安全存储**：app_secret、access_token、refresh_token已加密存储，不要在日志中打印

## 故障排查

### 1. Token刷新失败

检查日志：
```bash
grep "token刷新失败" logs/app.log
```

常见原因：
- refresh_token已过期（6个月）
- 网络请求超时
- 1688 API返回错误

### 2. 店铺不可用

检查数据库：
```bash
sqlite3 data/shop_credentials.db "SELECT shop_id, is_active, access_token_expires_at FROM shop_credentials;"
```

### 3. 授权失败

确认：
- redirect_uri配置正确
- app_key/app_secret正确
- 用户账号有权限
- 授权scope包含所需API权限

## 迁移指南

### 从单店铺配置迁移

原有的 `.env` 配置：
```
ALIBABA_ACCESS_TOKEN=xxx
```

迁移步骤：
1. 准备OAuth响应数据（如果只有access_token，需要重新授权获取refresh_token）
2. 通过API添加店铺
3. 验证新配置可用后，可以删除 `.env` 中的旧配置
