COMMENT ON SCHEMA listing_agent IS '1688 商品上架专用数据，按店铺管理飞书来源、上架任务、授权及工作流进度';

COMMENT ON TABLE listing_agent.listing_schema_version IS '上架应用已执行的数据库结构升级记录';
COMMENT ON COLUMN listing_agent.listing_schema_version.version IS '已执行的结构版本号';
COMMENT ON COLUMN listing_agent.listing_schema_version.applied_at IS '该版本的应用时间';

COMMENT ON TABLE listing_agent.shops IS '店铺档案及各店独立的飞书多维表格接收配置';
COMMENT ON COLUMN listing_agent.shops.shop_id IS '店铺唯一标识，用于关联任务、会话和授权';
COMMENT ON COLUMN listing_agent.shops.shop_name IS '工作台显示的店铺名称';
COMMENT ON COLUMN listing_agent.shops.feishu_app_id IS '访问该店铺多维表格的飞书应用标识';
COMMENT ON COLUMN listing_agent.shops.feishu_app_secret IS '飞书应用密钥，敏感信息';
COMMENT ON COLUMN listing_agent.shops.feishu_base_token IS '飞书多维表格的应用令牌，用于定位整份多维表格';
COMMENT ON COLUMN listing_agent.shops.feishu_table_id IS '多维表格内接收商品的具体数据表标识';
COMMENT ON COLUMN listing_agent.shops.feishu_ready_field IS '标记已接收的复选框列名，未勾选的记录待接收';
COMMENT ON COLUMN listing_agent.shops.auto_receive IS '是否允许该店自动接收飞书记录，同时受全局开关控制';
COMMENT ON COLUMN listing_agent.shops.is_active IS '店铺是否启用';
COMMENT ON COLUMN listing_agent.shops.created_at IS '店铺登记时间';
COMMENT ON COLUMN listing_agent.shops.updated_at IS '店铺配置最后修改时间';

COMMENT ON TABLE listing_agent.shop_credentials IS '各店铺的 1688 应用授权及令牌有效期';
COMMENT ON COLUMN listing_agent.shop_credentials.shop_id IS '授权所属的店铺标识，关联店铺档案';
COMMENT ON COLUMN listing_agent.shop_credentials.shop_name IS '授权记录中的店铺名称';
COMMENT ON COLUMN listing_agent.shop_credentials.member_id IS '授权的 1688 会员标识';
COMMENT ON COLUMN listing_agent.shop_credentials.app_key IS '1688 开放平台应用标识';
COMMENT ON COLUMN listing_agent.shop_credentials.app_secret IS '1688 开放平台应用密钥，敏感信息';
COMMENT ON COLUMN listing_agent.shop_credentials.access_token IS '调用 1688 接口的访问令牌，敏感信息';
COMMENT ON COLUMN listing_agent.shop_credentials.refresh_token IS '续期 1688 访问令牌的刷新令牌，敏感信息';
COMMENT ON COLUMN listing_agent.shop_credentials.access_token_expires_at IS '访问令牌到期时间';
COMMENT ON COLUMN listing_agent.shop_credentials.refresh_token_expires_at IS '刷新令牌到期时间';
COMMENT ON COLUMN listing_agent.shop_credentials.is_active IS '该店铺的 1688 授权是否启用';
COMMENT ON COLUMN listing_agent.shop_credentials.created_at IS '授权记录创建时间';
COMMENT ON COLUMN listing_agent.shop_credentials.updated_at IS '授权记录最后修改时间';
COMMENT ON COLUMN listing_agent.shop_credentials.last_refresh_at IS '最近一次刷新令牌的时间';

COMMENT ON TABLE listing_agent.listing_tasks IS '各店铺的商品上架任务及当前发布进度';
COMMENT ON COLUMN listing_agent.listing_tasks.task_id IS '上架任务唯一标识';
COMMENT ON COLUMN listing_agent.listing_tasks.shop_id IS '任务所属的店铺标识';
COMMENT ON COLUMN listing_agent.listing_tasks.state IS '任务当前所处的上架流程状态';
COMMENT ON COLUMN listing_agent.listing_tasks.revision IS '任务修订号，用于校验更新时的任务版本';
COMMENT ON COLUMN listing_agent.listing_tasks.created_at IS '任务创建时间';
COMMENT ON COLUMN listing_agent.listing_tasks.updated_at IS '任务最后更新时间';
COMMENT ON COLUMN listing_agent.listing_tasks.retention_until IS '任务保留截止时间，供过期清理使用';
COMMENT ON COLUMN listing_agent.listing_tasks.active_payload_sha256 IS '当前发布请求内容的 SHA-256 摘要';
COMMENT ON COLUMN listing_agent.listing_tasks.published_item_id IS '发布成功后由 1688 返回的商品标识';
COMMENT ON COLUMN listing_agent.listing_tasks.last_error IS '任务最近一次执行的错误信息';
COMMENT ON COLUMN listing_agent.listing_tasks.album_name IS '上传商品图片时使用的 1688 相册名称';
COMMENT ON COLUMN listing_agent.listing_tasks.auto_publish IS '是否允许任务自动发布商品';
COMMENT ON COLUMN listing_agent.listing_tasks.automation_failure_count IS '自动流程已累计的失败次数';
COMMENT ON COLUMN listing_agent.listing_tasks.automation_halted IS '任务的自动流程是否已暂停';

COMMENT ON TABLE listing_agent.task_state_events IS '上架任务从创建开始的状态变更历史';
COMMENT ON COLUMN listing_agent.task_state_events.event_id IS '自增的任务状态事件编号';
COMMENT ON COLUMN listing_agent.task_state_events.task_id IS '发生状态变更的上架任务标识';
COMMENT ON COLUMN listing_agent.task_state_events.from_state IS '变更前的任务状态，首次创建时为空';
COMMENT ON COLUMN listing_agent.task_state_events.to_state IS '变更后的任务状态';
COMMENT ON COLUMN listing_agent.task_state_events.revision IS '本次变更对应的任务修订号';
COMMENT ON COLUMN listing_agent.task_state_events.occurred_at IS '任务状态变更时间';

COMMENT ON TABLE listing_agent.agent_sessions IS '各店铺的上架助手会话及当前商品上下文';
COMMENT ON COLUMN listing_agent.agent_sessions.session_id IS '上架会话唯一标识';
COMMENT ON COLUMN listing_agent.agent_sessions.shop_id IS '会话所属的店铺标识';
COMMENT ON COLUMN listing_agent.agent_sessions.status IS '会话当前处理状态';
COMMENT ON COLUMN listing_agent.agent_sessions.revision IS '会话修订号，用于校验更新时的会话版本';
COMMENT ON COLUMN listing_agent.agent_sessions.goal_json IS '本次会话的上架目标和要求';
COMMENT ON COLUMN listing_agent.agent_sessions.product_context_json IS '会话中已收集的商品信息和素材引用';
COMMENT ON COLUMN listing_agent.agent_sessions.active_task_id IS '会话当前操作的上架任务标识';
COMMENT ON COLUMN listing_agent.agent_sessions.last_error IS '会话最近一次处理的错误信息';
COMMENT ON COLUMN listing_agent.agent_sessions.created_at IS '会话创建时间';
COMMENT ON COLUMN listing_agent.agent_sessions.updated_at IS '会话最后更新时间';
COMMENT ON COLUMN listing_agent.agent_sessions.metadata_json IS '会话来源、飞书记录等附加信息';

COMMENT ON TABLE listing_agent.agent_messages IS '上架助手会话中的消息记录';
COMMENT ON COLUMN listing_agent.agent_messages.message_id IS '消息唯一标识';
COMMENT ON COLUMN listing_agent.agent_messages.session_id IS '消息所属的会话标识';
COMMENT ON COLUMN listing_agent.agent_messages.role IS '消息发送方角色';
COMMENT ON COLUMN listing_agent.agent_messages.content IS '消息正文';
COMMENT ON COLUMN listing_agent.agent_messages.created_at IS '消息创建时间';
COMMENT ON COLUMN listing_agent.agent_messages.metadata_json IS '消息附加信息';

COMMENT ON TABLE listing_agent.agent_interactions IS '需要用户回答或确认的会话交互记录';
COMMENT ON COLUMN listing_agent.agent_interactions.interaction_id IS '交互唯一标识';
COMMENT ON COLUMN listing_agent.agent_interactions.session_id IS '交互所属的会话标识';
COMMENT ON COLUMN listing_agent.agent_interactions.type IS '交互类型';
COMMENT ON COLUMN listing_agent.agent_interactions.status IS '交互处理状态';
COMMENT ON COLUMN listing_agent.agent_interactions.reason_code IS '触发本次交互的原因代码';
COMMENT ON COLUMN listing_agent.agent_interactions.message IS '展示给用户的交互提示';
COMMENT ON COLUMN listing_agent.agent_interactions.options_json IS '可供用户选择的选项';
COMMENT ON COLUMN listing_agent.agent_interactions.answer_json IS '用户提交的回答或选择';
COMMENT ON COLUMN listing_agent.agent_interactions.created_at IS '交互发起时间';
COMMENT ON COLUMN listing_agent.agent_interactions.resolved_at IS '交互处理完成时间';

COMMENT ON TABLE listing_agent.agent_session_tasks IS '上架会话与任务的关联记录';
COMMENT ON COLUMN listing_agent.agent_session_tasks.session_id IS '关联的上架会话标识';
COMMENT ON COLUMN listing_agent.agent_session_tasks.task_id IS '关联的上架任务标识';
COMMENT ON COLUMN listing_agent.agent_session_tasks.created_at IS '关联建立时间';

COMMENT ON TABLE listing_agent.agent_task_commit_intents IS '从会话创建上架任务的提交记录，供中断后恢复';
COMMENT ON COLUMN listing_agent.agent_task_commit_intents.intent_id IS '任务提交意图唯一标识';
COMMENT ON COLUMN listing_agent.agent_task_commit_intents.session_id IS '发起提交的会话标识';
COMMENT ON COLUMN listing_agent.agent_task_commit_intents.task_id IS '本次提交要创建的上架任务标识';
COMMENT ON COLUMN listing_agent.agent_task_commit_intents.execution_input_sha256 IS '提交时任务执行输入的 SHA-256 摘要';
COMMENT ON COLUMN listing_agent.agent_task_commit_intents.execution_input_json IS '提交时任务执行输入的 JSON 快照';
COMMENT ON COLUMN listing_agent.agent_task_commit_intents.album_name IS '提交时指定的商品图片相册名称';
COMMENT ON COLUMN listing_agent.agent_task_commit_intents.status IS '任务提交处理状态';
COMMENT ON COLUMN listing_agent.agent_task_commit_intents.created_at IS '提交意图创建时间';
COMMENT ON COLUMN listing_agent.agent_task_commit_intents.completed_at IS '任务提交完成时间';
COMMENT ON COLUMN listing_agent.agent_task_commit_intents.last_error IS '最近一次提交失败的错误信息';

COMMENT ON TABLE listing_agent.agent_events IS '按发生顺序记录的上架会话事件';
COMMENT ON COLUMN listing_agent.agent_events.event_id IS '自增事件编号，用于按顺序增量读取';
COMMENT ON COLUMN listing_agent.agent_events.session_id IS '事件所属的会话标识';
COMMENT ON COLUMN listing_agent.agent_events.event_type IS '会话事件类型';
COMMENT ON COLUMN listing_agent.agent_events.payload_json IS '事件携带的业务数据';
COMMENT ON COLUMN listing_agent.agent_events.created_at IS '事件记录时间';

COMMENT ON TABLE listing_agent.agent_runs IS '上架助手各次运行的输入、结果和耗时记录';
COMMENT ON COLUMN listing_agent.agent_runs.run_id IS '本次运行唯一标识';
COMMENT ON COLUMN listing_agent.agent_runs.session_id IS '运行所属的会话标识';
COMMENT ON COLUMN listing_agent.agent_runs.status IS '本次运行状态';
COMMENT ON COLUMN listing_agent.agent_runs.input_json IS '运行开始时的输入参数';
COMMENT ON COLUMN listing_agent.agent_runs.result_json IS '本次运行产生的结果';
COMMENT ON COLUMN listing_agent.agent_runs.started_at IS '运行开始时间';
COMMENT ON COLUMN listing_agent.agent_runs.completed_at IS '运行结束时间';
COMMENT ON COLUMN listing_agent.agent_runs.error IS '运行失败时的错误信息';

COMMENT ON TABLE listing_agent.agent_assistant_actions IS '需要确认的助手操作及其执行结果';
COMMENT ON COLUMN listing_agent.agent_assistant_actions.action_id IS '助手操作唯一标识';
COMMENT ON COLUMN listing_agent.agent_assistant_actions.session_id IS '操作所属的会话标识';
COMMENT ON COLUMN listing_agent.agent_assistant_actions.task_id IS '操作涉及的上架任务标识';
COMMENT ON COLUMN listing_agent.agent_assistant_actions.intent IS '助手识别出的用户操作意图';
COMMENT ON COLUMN listing_agent.agent_assistant_actions.capability IS '操作涉及的能力，例如标题或属性处理';
COMMENT ON COLUMN listing_agent.agent_assistant_actions.arguments_json IS '待执行操作的参数';
COMMENT ON COLUMN listing_agent.agent_assistant_actions.session_revision IS '发起操作时的会话修订号';
COMMENT ON COLUMN listing_agent.agent_assistant_actions.task_revision IS '发起操作时的任务修订号';
COMMENT ON COLUMN listing_agent.agent_assistant_actions.idempotency_key IS '防止同一操作重复执行的唯一键';
COMMENT ON COLUMN listing_agent.agent_assistant_actions.status IS '操作的确认和执行状态';
COMMENT ON COLUMN listing_agent.agent_assistant_actions.expires_at IS '用户确认操作的截止时间';
COMMENT ON COLUMN listing_agent.agent_assistant_actions.created_at IS '操作发起时间';
COMMENT ON COLUMN listing_agent.agent_assistant_actions.resolved_at IS '操作处理结束时间';
COMMENT ON COLUMN listing_agent.agent_assistant_actions.result_json IS '操作处理结果';

COMMENT ON TABLE listing_agent.listing_image_generations IS '商品图片生成记录，每个任务可保留多个生成版本';
COMMENT ON COLUMN listing_agent.listing_image_generations.task_id IS '图片所属的上架任务标识';
COMMENT ON COLUMN listing_agent.listing_image_generations.revision IS '任务内的图片生成版本号';
COMMENT ON COLUMN listing_agent.listing_image_generations.selected IS '是否为该任务当前选用的图片版本';
COMMENT ON COLUMN listing_agent.listing_image_generations.data IS '图片生成输入、素材、阶段和结果的完整记录';

COMMENT ON TABLE listing_agent.listing_image_commands IS '按接收顺序处理的商品图片生成操作指令';
COMMENT ON COLUMN listing_agent.listing_image_commands.command_id IS '图片操作指令唯一标识';
COMMENT ON COLUMN listing_agent.listing_image_commands.command_order IS '自增的指令接收顺序号';
COMMENT ON COLUMN listing_agent.listing_image_commands.task_id IS '指令所属的上架任务标识';
COMMENT ON COLUMN listing_agent.listing_image_commands.revision IS '指令针对的图片生成版本号';
COMMENT ON COLUMN listing_agent.listing_image_commands.operation IS '图片操作类型，例如重试';
COMMENT ON COLUMN listing_agent.listing_image_commands.payload IS '图片操作指令的 JSON 参数';
COMMENT ON COLUMN listing_agent.listing_image_commands.status IS '图片操作指令处理状态';
COMMENT ON COLUMN listing_agent.listing_image_commands.error IS '指令处理失败的错误信息';

COMMENT ON TABLE listing_agent.uploaded_video_references IS '已上传视频的 1688 引用，供相同来源文件复用';
COMMENT ON COLUMN listing_agent.uploaded_video_references.cache_scope IS '视频可复用的账号范围，用于隔离不同账号';
COMMENT ON COLUMN listing_agent.uploaded_video_references.source_sha256 IS '原视频文件的 SHA-256 摘要，用于识别相同文件';
COMMENT ON COLUMN listing_agent.uploaded_video_references.video_id IS '1688 返回的视频标识';
COMMENT ON COLUMN listing_agent.uploaded_video_references.source_task_id IS '提供原视频的上架任务标识';
COMMENT ON COLUMN listing_agent.uploaded_video_references.video_name IS '已上传的视频名称';
COMMENT ON COLUMN listing_agent.uploaded_video_references.updated_at IS '视频引用最后更新时间';

COMMENT ON TABLE listing_agent.checkpoint_migrations IS 'LangGraph 检查点存储已执行的结构升级记录';
COMMENT ON COLUMN listing_agent.checkpoint_migrations.v IS '已执行的 LangGraph 检查点迁移版本号';

COMMENT ON TABLE listing_agent.checkpoints IS 'LangGraph 工作流执行快照，供中断后恢复运行';
COMMENT ON COLUMN listing_agent.checkpoints.thread_id IS '工作流执行线程标识，串联同一次执行的检查点';
COMMENT ON COLUMN listing_agent.checkpoints.checkpoint_ns IS '检查点命名空间，用于区分主图和子图';
COMMENT ON COLUMN listing_agent.checkpoints.checkpoint_id IS '当前检查点标识';
COMMENT ON COLUMN listing_agent.checkpoints.parent_checkpoint_id IS '上一检查点标识，用于追溯执行历史';
COMMENT ON COLUMN listing_agent.checkpoints.type IS '检查点数据的序列化类型';
COMMENT ON COLUMN listing_agent.checkpoints.checkpoint IS '工作流状态快照及各通道的数据版本';
COMMENT ON COLUMN listing_agent.checkpoints.metadata IS '检查点来源、执行步数等附加信息';

COMMENT ON TABLE listing_agent.checkpoint_blobs IS '按版本存储的工作流状态通道数据，供检查点引用';
COMMENT ON COLUMN listing_agent.checkpoint_blobs.thread_id IS '通道数据所属的工作流线程标识';
COMMENT ON COLUMN listing_agent.checkpoint_blobs.checkpoint_ns IS '通道数据所属的检查点命名空间';
COMMENT ON COLUMN listing_agent.checkpoint_blobs.channel IS '工作流状态通道名称';
COMMENT ON COLUMN listing_agent.checkpoint_blobs.version IS '该通道的数据版本号';
COMMENT ON COLUMN listing_agent.checkpoint_blobs.type IS '通道数据的序列化类型';
COMMENT ON COLUMN listing_agent.checkpoint_blobs.blob IS '序列化后的通道二进制数据';

COMMENT ON TABLE listing_agent.checkpoint_writes IS '工作流各节点在检查点之间产生的中间写入记录';
COMMENT ON COLUMN listing_agent.checkpoint_writes.thread_id IS '写入所属的工作流线程标识';
COMMENT ON COLUMN listing_agent.checkpoint_writes.checkpoint_ns IS '写入所属的检查点命名空间';
COMMENT ON COLUMN listing_agent.checkpoint_writes.checkpoint_id IS '本次写入关联的检查点标识';
COMMENT ON COLUMN listing_agent.checkpoint_writes.task_id IS '产生写入的 LangGraph 内部执行任务标识';
COMMENT ON COLUMN listing_agent.checkpoint_writes.idx IS '同一内部任务中的写入序号';
COMMENT ON COLUMN listing_agent.checkpoint_writes.channel IS '写入目标通道名称';
COMMENT ON COLUMN listing_agent.checkpoint_writes.type IS '写入内容的序列化类型';
COMMENT ON COLUMN listing_agent.checkpoint_writes.blob IS '序列化后的写入内容';
COMMENT ON COLUMN listing_agent.checkpoint_writes.task_path IS '产生写入的内部任务在工作流中的执行路径';
