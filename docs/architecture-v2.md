# 上架运行架构

Agent Session 是创建入口，提交后生成不可变 ListingExecutionInput 和素材快照。Agent Run 调度父 LangGraph，并持久化执行状态、节点事件及 checkpoint。

- 标题：项目内代码化 LangGraph，读取外部关键词证据并调用模型。
- 属性：项目内代码化 LangGraph，读取平台 Schema、商品事实与同行证据。
- 图片：引用独立 image-agent 源码构建原生子图。上架只转换输入、接收逐图审核和保存交付分组，生成与返工规则归生图模块所有。

标题和属性目前仍拥有各自的能力断点；图片已继承父图 checkpoint。不能将当前状态称为三路已全部完成原生子图改造。

三路完成后汇合。失败保留在对应节点，不中断其他独立路径；缺项统一在商品表单补全。DraftAssemblyWorkflow 仅消费类型化结果，没有旧结果读取器。ListingReviewService 保护人工字段、版本确认和发布策略。PayloadWorkflow 负责平台上传、动态表单校验与发布参数锁定；未知发布结果禁止重发。

图片数据分工：生图模块 PostgreSQL 保存原始图片、图位、尝试和审核；父图 SQLite 保存整个执行及嵌套子图 checkpoint；上架 output/{task_id}/image_agent 保存任务关联、正式交付分组及发布副本。

部署与接口见 [能力说明](ai-workflows.md)。真实平台和模型的验收必须与隔离回归分别记录。
