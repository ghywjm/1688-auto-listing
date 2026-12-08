# 标题候选交付与差异审核调整

## 用户确认的规则

候选之间差异不足不能使单条标题被判不合格。组装草稿前仍停在商品资料处理点，
运营应能看到所有长度合格的候选，选择或修改最终标题后再明确确认。

## 实施

- CandidateCheck 在模型响应边界将 DIFFERENCE_INSUFFICIENT 转为 warning_codes/warning_reasons。
  差异只作为建议，不参与总体失败判定；其他堆词、事实冲突等失败仍保留。审核提示词同步替换，评分不因候选相似扣分。
- validate_titles 每轮记录恰好 60 字单位的标题原文，跨轮按完整文本去重累计，不因同槽位修复、最后一轮过短或最终能力失败而删除。
- 结果新增 review_candidates，保留首次轮次、字单位、其他硬校验结果和语义审核记录；TitleResultStore 完整保存/读取。
- listing_review 的 product.title_candidates 返回供运营选择的长度合格原文；candidates.title.review_candidates 返回详细审核意见。
  其他审核失败不阻止其出现在运营候选中，也不意味着自动审核通过。all_candidates 仍保存全部原文供追溯。
- 使用现有 PATCH review 的 selected_title 保存人工选择；资料确认点及版本/发布门禁不变。
  人工重试结果仍只入候选，不自动覆盖人工选择。

本轮没有重新实现 UI；先前 UI 已删除，此次交付落实在后端商品资料接口和持久化结果。

## 已有真实任务候选恢复

任务 SUBGRAPH_FLOWER_20261208T102259Z：从每轮真实 checkpoint 读取已有标题与审核记录，
使用新候选累积逻辑恢复 7 条长度合格原文，写入同任务商品资料，revision=2。
selected_title 仍为空，confirmed_revision=null。原 Run 执行结果不改，未重跑模型或采集，未使用人工重试，未确认或发布。

恢复前商品资料已备份在任务 verification/review_before_title_choices.json；恢复后的候选记录在
verification/operator_title_choices.json。所有 7 条包含在 listing_review.json 和 GET review 响应。

## 验证

新增 4 项回归：差异单独失败转提示、不移除真实内容失败、跨轮保留/去重候选且最终过短不丢失、
资料 API 展示/保存选择以及标题结果存储往返。定向测试通过。
全量：833 passed，1 skipped，1 failed；唯一失败仍为历史中文注释基线检查，本次新增缺口 0。
修改范围 Ruff lint/format、compileall、标题图 mypy、受保护发布核心 3 文件 mypy、git diff --check 均通过。

本轮未修改 SYCM、属性并行恢复或其他能力的逻辑，未发起新的付费调用，未启动 8080。
