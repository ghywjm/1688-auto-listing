# 前端快速启动

1. 在项目根目录执行 `./start_backend.sh`，确认 `GET http://127.0.0.1:4060/health` 成功。
2. 在另一个终端执行 `./frontend/start.sh`。
3. 打开 `http://127.0.0.1:8080/#/tasks`。

正式路由：

- `#/tasks`：任务列表。
- `#/create`：创建任务。
- `#/task/<taskId>`：执行工作台。
- `#/operations`：运营配置。

两个启动脚本分别读取项目配置；浏览器无需填写 API Key。
