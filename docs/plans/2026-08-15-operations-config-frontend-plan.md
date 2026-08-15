# 运营配置前端真实接入计划

## 目标

将运营配置页从示例数据切换为后端现有 `/api/v2/operations-config` 接口，保留单页编辑体验，并确保 Excel 导入、导出和在线保存都使用同一份真实工作簿。

## 接口契约

- `GET /api/v2/operations-config`：读取 `logistics_profiles` 和 `pricing_rules`。
- `PUT /api/v2/operations-config`：整表校验并保存；后端负责备份与失败恢复。
- `POST /api/v2/operations-config/upload`：上传且校验 `.xlsx`，成功后返回新配置。
- `GET /api/v2/operations-config/download`：下载当前 `operations.xlsx`。

## 实施步骤

1. 增加前端静态契约测试，禁止示例数据、TODO 和模拟延迟重新进入页面逻辑。
2. 接入读取与保存，保存后用服务端响应覆盖当前表格，避免前后端状态漂移。
3. 增加隐藏文件选择器完成 Excel 导入；校验扩展名，并在成功后显示真实配置。
4. 下载接口返回 Blob 后创建临时下载链接，文件名统一为 `operations.xlsx`。
5. 增加空表阻断、重复款式/起订量校验与未保存变更提示，降低错误配置进入草稿组装的风险。
6. 运行运营配置后端测试、前端契约测试和 Vite 生产构建，再独立提交。
