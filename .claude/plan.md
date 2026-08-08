# 视频上传功能实现方案

## 范围
- **仅实现 primaryVideo（主图视频）**
- 视频在 `prepare-payload` 阶段准备，与图片上传同步
- videoId 作为 formValues 一部分在 publish 时提交
- **不实现** detailVideo 和 attach API（文档不明确）

## 数据模型

### 1. domain/video.py（新文件）
```python
from pydantic import BaseModel

class VideoCenterGetResult(BaseModel):
    video_id: int
    address: str  # 转码后的播放地址
    name: str
    time_length: int  # 秒
    video_type: str
    
    @property
    def is_ready(self) -> bool:
        return bool(self.address)
```

### 2. domain/draft.py
在 DraftImages 后添加：
```python
class DraftVideos(BaseModel):
    main_video_url: str | None = None
    main_video_local_path: str | None = None

class ProductDraft:
    # 现有字段...
    videos: DraftVideos = Field(default_factory=DraftVideos)
```

## API 客户端

### adapters/alibaba1688_client.py
添加两个方法：

```python
def upload_video(
    self,
    file_name: str,
    *,
    file_url: str | None = None,
    file_data: bytes | None = None
) -> int:
    """上传视频到视频中心，返回 videoId"""
    # namespace: com.alibaba.multimedia
    # api: alibaba.video.videocenter.upload
    # 使用 file_url 或 file_data（multipart）
    # 返回 result.videoId

def get_video(self, video_id: int) -> VideoCenterGetResult:
    """查询视频转码状态"""
    # api: alibaba.video.videocenter.get
    # 返回 VideoCenterGetResult
```

## 工作流集成

### orchestration/payload_workflow.py
在 `prepare()` 方法中，图片上传后添加：

```python
# 1. 检查 artifact 缓存
artifact_path = task.artifact_path("video/main_video_id.json")
if artifact_path.exists():
    video_id = json.loads(artifact_path.read_text())["video_id"]
else:
    # 2. 确定视频来源
    if draft.videos.main_video_url:
        video_id = client.upload_video("main.mp4", file_url=draft.videos.main_video_url)
    elif draft.videos.main_video_local_path:
        # 使用 InputDirectoryResolver 校验路径
        file_data = read_local_video(draft.videos.main_video_local_path)
        video_id = client.upload_video("main.mp4", file_data=file_data)
    else:
        video_id = None
    
    # 3. 保存到 artifact
    if video_id:
        artifact_path.parent.mkdir(parents=True, exist_ok=True)
        artifact_path.write_text(json.dumps({"video_id": video_id}))

# 4. 检查转码状态
if video_id:
    result = client.get_video(video_id)
    if not result.is_ready:
        raise PayloadValidationError("视频正在转码，请稍后重试 prepare-payload")
```

## Payload 构建

### services/payload_service.py
1. 从 `_NON_SUBMITTABLE_COMPONENT_IDS` 移除 `"primaryVideo"`
2. 修改 `build_publish_payload` 签名，添加 `main_video_id: int | None = None`
3. 在构建 formValues 时添加：
```python
if main_video_id:
    form_values["primaryVideo"] = {
        "mainVideoId": str(main_video_id),
        "introVideoId": ""
    }
```

### orchestration/payload_workflow.py
在调用 `build_publish_payload` 时传入 videoId：
```python
payload = build_publish_payload(
    # 现有参数...
    main_video_id=video_id
)
```

## API 端点

### web/task_v2_routes.py
新增端点：
```python
@router.post("/api/v2/tasks/{task_id}/videos")
def set_task_videos(task_id: str, body: SetVideosRequest):
    # 1. 通过 workflow 加载 draft（不直接访问 DraftStore）
    # 2. 更新 draft.videos
    # 3. 保存 draft（带 expected_revision）
    # 4. 返回更新后的 revision
```

请求体：
```python
class SetVideosRequest(BaseModel):
    main_video_url: str | None = None
    main_video_local_path: str | None = None
```

### web/app.py
注册路由（如未注册）：
```python
app.include_router(task_v2_routes.router)
```

## 本地文件处理

### services/input_image_service.py
添加视频读取函数（复用 InputDirectoryResolver 安全机制）：
```python
def read_local_video(relative_path: str) -> bytes:
    resolver = InputDirectoryResolver(inputs_dir)
    abs_path = resolver.resolve(relative_path)
    
    # 校验文件大小（50MB 限制）
    if abs_path.stat().st_size > 50 * 1024 * 1024:
        raise ValueError("视频文件不能超过 50MB")
    
    # 校验 MIME 类型（video/mp4 等）
    # 读取文件内容并返回
```

## 重试机制
- 任务保持在 `ASSET_PREPARING` 状态
- 用户看到 `last_error: "视频正在转码，请稍后重试 prepare-payload"`
- 再次调用 `prepare-payload` 时，从 artifact 读取 videoId，重新检查 `is_ready`
- 转码完成后，工作流继续进入 `READY_FOR_PUBLISH`

## 测试策略
1. 单元测试：mock client 的 upload/get 方法
2. 集成测试：使用真实视频 URL 测试转码等待逻辑
3. 端到端测试：完整 draft → prepare → publish 流程

## 风险控制
- 仅实现有官方示例的 primaryVideo
- 本地文件使用现有安全机制（inputs/ 白名单）
- artifact 缓存确保幂等重试
- 转码未完成时明确提示用户重试
