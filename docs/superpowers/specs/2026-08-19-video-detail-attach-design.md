# 详情视频关联（videocenter.attach）设计

## 背景

`primaryVideo.mainVideoId` 已在 `prepare-payload` 阶段随发布 payload 一起提交，并在真实发布验证中确认主图视频展示位工作正常。但 `introVideoId` 字段虽然一并传给了 `alibaba.new.product.add`，1688 前端并不认识这个字段，商品详情页实际只展示了一个视频（主图视频），介绍视频（`intro_video`）没有任何展示位生效。

用户提供了 1688 官方文档，确认存在专门的接口 `alibaba.video.videocenter.attach`（命名空间 `com.alibaba.multimedia`），用于把已上传视频关联到商品的指定展示位（`location`：`mainPictureVideo` / `detailVideo` / `all`）。文档明确写明：

> 商品上传后如果立即调用该 API 绑定视频会导致商品写入锁抢占失败，进而导致商品绑定视频失败，因此使用时要在商品上传完成后再调用。

这意味着 `attach` 不能在 `prepare-payload` 阶段（发布前）调用，必须在 `publish()` 拿到 `itemId` 之后才能调用。

## 目标

让 `intro_video` 上传后真正显示在商品详情视频位，同时不改变用户"一次发布搞定所有素材"的心智模型——不需要在发布之后再手动点一次"绑定视频"。

## 范围

- 只给 `intro_video` 调用 `attach`（`location=detailVideo`）。
- `main_video` 保持现状不动：继续走 `primaryVideo.mainVideoId` 随 payload 一起发布，不追加 attach 调用。理由：`mainVideoId` 已验证在主图位正常展示，属于已工作的路径，不需要额外做双重绑定；只补上确实缺失的 `intro_video` 展示位。
- 不实现 `detach` / `list` / `modify` / `delete` / `videoCheck`（管理类接口，非本次目标）。

## 触发时机与流程编排

在 `PublishWorkflow.publish()` 内部，紧跟在拿到 `itemId`、写入 `publish_result.json`、状态推进到 `PUBLISHED` 之后，追加一步：

1. 读取该任务缓存的 `intro_video` videoId（`output/{job_id}/video/intro_video_id.json`，若不存在则跳过，不报错——说明该任务没有配置介绍视频）。
2. 调用 `alibaba.video.videocenter.attach`，参数 `productId=item_id`、`location=detailVideo`、`videoId=<intro_video_id>`。
3. 无论成功还是失败，`publish()` 本身仍返回发布成功结果（`item_id` 等）；不会因为 attach 失败而让整个发布流程报错或回滚任务状态。

用户侧感知：仍然是"发一次请求，商品和视频都处理好了"，attach 这一步对用户不可见，是 `publish()` 内部的补充动作，不新增任何 API 端点或前端操作步骤。

文档要求"不能立即调用"，因此在 `product.add` 成功返回和调用 `attach` 之间插入短暂等待（复用现有 `_upload_single_video` 里等转码的 `time.sleep` 模式，取 5 秒），降低写锁抢占概率。

## 幂等性

在 `output/{job_id}/video/intro_video_attach.json` 写入标记文件（成功后记录 `{"video_id": ..., "product_id": ..., "attached_at": ...}`）。`publish()` 每次执行到这一步时先检查该标记：

- 标记已存在且 `video_id`/`product_id` 与当前一致 → 跳过，不重复调用 attach。
- 标记不存在 → 调用 attach，成功后写入标记。

这与现有 `_load_existing_success()` 的重复调用保护配合：如果任务已经是 `PUBLISHED` 状态，`publish()` 会直接走 `_load_existing_success()` 提前返回本地回执，根本不会走到 attach 这一步，所以正常重复调用不会重复 attach。这个幂等标记主要保护的场景是：`publish()` 在 attach 步骤之前或期间异常退出（比如进程崩溃）、状态已经是 `PUBLISHED` 但 attach 还没做或没做完，此后修复问题重新触发一次“补做 attach”的路径。

## 错误处理

`attach` 调用失败（网络异常、1688 返回 `success:false`、`result:false`）时：

- 捕获异常，写入 `output/{job_id}/video/intro_video_attach_error.json`（记录失败原因和时间），同时写一条 `last_error`-style 的警告日志。
- **不抛出异常**，`publish()` 正常返回成功结果。商品本身已经在 1688 后台创建成功，不应因为详情视频这个次要功能失败而让用户以为整次发布失败。
- 用户如果需要确认详情视频是否绑定成功，需要自行查看 1688 后台商品页面，或后续查看这个错误文件（本次不新增专门的查询 API，不在范围内）。

## 代码改动点

1. **`Alibaba1688Client`**（`adapters/alibaba1688_client.py`）：新增 `attach_video(product_id: str, video_id: int, location: str) -> bool` 方法，参照 `upload_video`/`get_video` 现有风格，调用 `_call("alibaba.video.videocenter.attach", ..., namespace="com.alibaba.multimedia")`，解析 `result` 字段返回布尔值。

2. **`PublisherGateway` Protocol**（`orchestration/payload_workflow.py` 或独立位置，视当前 Protocol 定义位置而定）：新增 `attach_video` 方法签名，供 `PublishWorkflow` 依赖注入使用。

3. **`PublishWorkflow`**（`orchestration/publish_workflow.py`）：
   - 构造函数新增依赖：`publisher`（已有，复用现有依赖注入的 1688 客户端）、`artifact_store`（已有）。
   - `publish()` 方法内，在状态推进到 `PUBLISHED` 之后、`return result` 之前，调用新增的私有方法 `_attach_intro_video(job_id, item_id)`。
   - 新增私有方法 `_attach_intro_video`：读取缓存的 intro video id → 检查幂等标记 → sleep 等待 → 调用 `attach_video` → 写标记或错误文件，全程 try/except 兜底不向上抛。

4. **`app.py`**：`PublishWorkflow` 构造处补充新依赖（如果需要传入 artifact_store，目前是否已经传入需要确认——现有代码已经有 `artifacts` 参数，可以复用）。

## 测试计划

- 单测：`_attach_intro_video` 在以下场景的行为：
  - 无 intro video 缓存文件 → 跳过，不报错
  - 有缓存、attach 成功 → 写入成功标记
  - 有缓存、attach 失败（模拟异常）→ 写入错误文件，`publish()` 仍返回成功
  - 已有成功标记 → 跳过重复调用（验证幂等）
- 复用现有 `VideoAlbumClient` 测试夹具风格（`tests/unit/test_payload_workflow.py`），为 `attach_video` 新增对应的 fake 实现。

## 不在本次范围内

- `main_video` 不追加 attach 调用。
- 不新增前端/API 层面向用户展示 attach 状态的查询接口。
- 不处理"用户先发布、后来才补充配置 intro_video"的场景——如果发布时没有 intro_video 缓存文件，直接跳过，不支持事后补绑定（需要重新走一次 publish 触发路径，但 `_load_existing_success` 会拦截重复发布；这个场景超出本次范围，暂不处理）。
