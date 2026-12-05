# 上架项目 SYCM 接口适配验收

日期：2026-10-19，Asia/Shanghai。仓库：`/Users/bln/1688商品发布/1688上架`。

## 结论

上架标题链路已适配当前 SYCM HTTP 服务，查询统一为近 30 天。使用上架项目现有 `.env` 中的
地址、凭据完成真实查询，两轮任务均 `succeeded`，雷锋帽 22/22 条、贝雷帽 31/31 条，
实际日期均为 **2026-09-19 至 2026-10-18**。没有修改真实鉴权配置，没有调用模型或发布商品。

本地上架后端已重启加载当前源码，`http://127.0.0.1:4060/health` 返回
`{"status":"ok","service":"1688-auto-listing"}`。重启前只读核对当前状态数据库，
没有 Agent run、待恢复提交意图或上架任务。SYCM 服务继续使用 `http://127.0.0.1:5090`。

## 修改范围

- 适配器和应用端口的默认时间统一为 `30d`，传 `7d` 在提交前直接拒绝；移除旧的重复 Port 声明和 `fallback` 结果字段。
- 使用 `jobs` 提交及 `wait` 长轮询，保留原接口路径和 Bearer 鉴权；提交失败不进入轮询，不自动重复提交。
- 从 `progress.total/finished` 正确读取查询总数、已完成数；校验终态、任务 ID、店铺、子项店铺及返回查询词，防止串任务、串店或漏项后误报成功。
- 接收当前结构化 `skipped_queries`、逐项 `status`、`complete`、`next_action`、警告和顶层业务失败，不仅检查 HTTP 200。
- 排名、分数、级别、六项指标、查询来源、任务 ID、店铺身份、实际日期、完整性及缓存标识保留到候选词来源记录，null 和真实零保持原值。
- 仅 `success=true/status=ok/complete=true` 的子项进入正常词池；部分失败保留成功项，并记录失败项、原因和登录刷新动作。
- 商品词与核心词去重后，SYCM 优先查询前三个词；超过接口上限的词明确记录为未查询，避免原来可能发送四个词而整批返回 422。
- 使用单调时钟计算等待预算，提交及长轮询共用 120 秒；每次 HTTP 超时受剩余预算限制，已取得任务 ID 的本地超时错误保留该 ID，不自动取消或重提远端任务。
- SYCM 等待在线程中执行，避免阻塞异步标题图；节点成功或异常退出时关闭所拥有的 SYCM HTTP 客户端。
- 新增可选 `SYCM_SHOP_ID`，留空沿用采集服务默认店铺。此标识与上架授权店铺 ID 分别配置；本次没有自动推断店铺映射，也没有完成第二店铺真实切换验收。

主要文件：

- `src/auto_listing/adapters/sycm_collector_http.py`
- `src/auto_listing/application/ports.py`
- `src/auto_listing/services/keyword_source_collector.py`
- `src/auto_listing/agent/title_capability_graph.py`
- `src/auto_listing/services/candidate_terms_standardizer.py`
- `src/auto_listing/config_old.py`、`.env.example`
- `scripts/verify_sycm_integration.py`、`docs/ai-workflows.md`

## 真实调用

均使用 `Settings()` 读取上架项目实际配置，通过修改后的适配器提交和长轮询。
当前未配置 `SYCM_SHOP_ID`，服务返回并绑定 `sycm_account_01`；两个子结果的店铺校验通过。
每个查询请求 Top10，完整条数统计来自 `raw_count/record_count`，不代表响应包含全部原始行。

| 轮次 | 调用时间 | 缓存 | 两个词整体耗时 | 任务终态 | 条数 |
|---|---|---|---:|---|---|
| 首轮 | 16:34:09 至 16:34:12 | 两项均未缓存 | 2.415714 秒 | succeeded，完成 2/2 | 22/22、31/31 |
| 最终代码复验 | 16:37:33 至 16:37:34 | 两项均命中缓存 | 0.544080 秒 | succeeded，完成 2/2 | 22/22、31/31 |

计时是一次适配器调用的总时长：从提交 HTTP 任务前到长轮询终态解析结束，包含两个查询、
店铺节奏、任务提交、轮询检测间隔和响应解析。缓存命中仍经过 job 提交及长轮询，
不能将本表耗时与单查接口的缓存耗时直接比较；以上均为本机小样本实测。

首轮 job：`sycm_1792398850_eae599c0ee`；复验 job：`sycm_1792399053_968f44b30c`。

证据：

- `sycm-integration.json`：首轮未缓存完整解析结果与耗时。
- `sycm-integration-followup.json`：最终代码复验完整解析结果与耗时。

两种词的 Top3 分别为：

- 雷锋帽：东北大花雷锋帽、雷锋帽、帽子雷锋帽。
- 贝雷帽：贝雷帽婴儿一岁、贝雷帽秋冬、贝雷帽女。

## 回归验证

**120 passed**，11 个既有 Pydantic/datetime 弃用警告。验证范围为 SYCM 适配器、关键词采集、
配置、标题能力相关单元测试、图片关键词过滤、关键词规划、关键词修正和标题业务契约。

新增覆盖包括：固定 30 天参数、请求去重及上限、提交业务失败、未知任务状态、任务/店铺不匹配、
错误查询词、进度不一致、结构化跳过项、部分成功、六项指标及实际日期流转、未完成结果过滤、
提交消耗等待预算、非 JSON 响应不回显正文、事件循环继续运行、节点退出关闭客户端。

修改文件的 `ruff check` 和 `git diff --check` 通过。

真实验收验证了当前单店铺的 SYCM 调用；完整标题生成、多店铺切换、云端部署及商品发布不在本次验收范围。
此前 SYCM 上游出现过偶发非 JSON 响应，本次两轮成功不能证明长期稳定性；调用层保留逐项失败处理。

## 复验命令

```bash
.venv/bin/python scripts/verify_sycm_integration.py \
  --product-name 雷锋帽 --core-keyword 贝雷帽 \
  --output /tmp/sycm-listing-verification.json
```

配置与调用说明见 `docs/ai-workflows.md` 的“生意参谋接入”。
