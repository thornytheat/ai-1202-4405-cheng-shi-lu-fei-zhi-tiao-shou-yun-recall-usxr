# 城市绿废枝条收运召回接口约定

## 查询

请求使用 JSON 对象。`request_id` 在同一读者下唯一，完全相同的重试读取已签发回执。`subject` 关联同一次业务，`text` 是原始查询。`district`、`category` 可限制地区与枝条类别，`branch_cm` 描述请求规格。`amount` 与 `limit` 为正整数。`from_request` 关联本读者同一业务的前序回执。

`at` 是 UTC Unix 秒，可省略。目录、词典和观测取当时版本。历史请求仍需通过现在的授权和禁令。目录条目、关闭令和有效期均使用 `[opens, closes)`。

## 目录与限制

一个目录条目由 `identifier`、`title`、`detail`、`source`、`district`、`category`、`tags`、`audience`、`opens`、`closes`、`capacity`、`branch_cm`、`quality`、`fallback`、`flags` 和 `partner` 给出。`sequence` 为来源端单调游标，`upsert` 替换条目，`withdraw` 保留游标并移出当前目录。`fallback` 的单位为 kg，在没有可用观测时使用。枝条直径、夹杂树根和装斗方式导向不同车次。

`POST /api/admin/stage` 使用 `draft, expected_generation, changes` 准备增量，`publish` 使用 `draft, effective_at` 签发，`restore` 使用 `target_generation, expected_generation, effective_at` 恢复旧内容并保留当前游标。相同编号和版本的相同操作可重试，提交到旧世代会得到 409。`restrictions` 用 `rules` 全量替换现行限制，包含 `kind, selector, subject, opens, closes, reason`。授权的 `subject` 为 `principal:role`，角色须出现在条目 `audience`。

## 检索与在线特征

主通道采用超额词频相对背景，只统计可见且通过准入的目录。第二候选来源为 `ordered_titles`。系统以 `weight / (rrf_floor + rank)` 合并两个通道，原始分数不跨通道直接比较。名次和平分按标识稳定打破。

`observations` 用 `rows` 追加 `spare_kg`，包含 `identifier, field, sampled, received, schema, unit, value, origin`。`lexicon` 用 `entries` 提交 `source, target, priority, scope`。两者均带 `expected_generation` 与 `effective_at`。第 2 版使用 kg，第 1 版的 t 按 `legacy_factor` 转换。采样与交付两时刻都不晚于查询时才可用，并受 `feature_ttl` 约束。选择最近截面中的保守分位点，不将单个延迟事件重复计入。

## 绿废标签、排除词与语义换版

目录条目的 `tags`（绿废标签）与标题、详情同属正文检索语料：仅以标签承载同义词的车次仍可被俗称查询召回。词典条目带 `scope`，片区专用条目对该片区优先于全局条目，其余片区不受影响；同编号同版本的相同提交为幂等重试，不新增世代，提交到旧世代返回 409，失败的整批提交保留旧版继续回读。

查询中的 `-"词语"` 为排除词。带 `from_request` 的追问若含指代词，前序回执的排除词随上下文沿用（回执 `excluded_terms`），被排除材料不会因未重申排除而回到前列。排除按归一化子串匹配，覆盖标识、标题、详情与标签。

若前单使用的俗称在当前片区新版词典中被改指新叫法，检索入口按 `semantic_shift_policy` 裁定：`legacy` 沿用前单旧义以保连贯，`current` 依新词典解释并在回执提示口径变动。回执 `semantics` 写明策略、当前词典版本以及每个换指片段的旧词、新词与前后世代；无换指时 `shifts` 为空。追问加载前单时不因上游换版直接 409，准入与窗口仍按当前版本复核。

## 签发与反馈

`haul_slots` 是最终列表，`selection` 是给园林收运调度员的业务摘要。`rejected` 给出过滤原因汇总，未授权条目不参与候选统计。`binding` 记录目录、词典、限制和观测版本。上游换版后旧回执返回 `edition_changed`，客户端以新请求编号重新查询。反馈字段为 `request_id, action_id, kind, item_id, note`，同一 `action_id` 可安全重试。
