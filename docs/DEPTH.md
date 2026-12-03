# 城市绿废枝条收运召回的数据处理

- 领域 AI/ML / 搜索与推荐

## 功能模块

| 模块 | 操作 | 对外入口 | 核心文件 | 测试 |
|---|---|---|---|---|
| M1 词典与上下文 | 输入“树枝上门”，查找当前有效叫法“枝条收运”并保留位置。 | lexicon | `src/branchhaul/waste_intake/contracts.py` `src/branchhaul/waste_intake/phrases.py` `src/branchhaul/waste_intake/service.py` | `tests/test_waste_intake.py` |
| M2 目录增量与签发 | 车队派单员隔离坏行，签发或恢复修枝废料上门收运预约相关名册。 | stage、publish、restore | `src/branchhaul/hauler_rotas/contracts.py` `src/branchhaul/hauler_rotas/changes.py` `src/branchhaul/hauler_rotas/service.py` | `tests/test_hauler_rotas.py` |
| M3 准入和限制 | 枝条直径、夹杂树根和装斗方式导向不同车次。窗口与限制版本按请求时刻读取。 | restrictions | `src/branchhaul/load_acceptance/contracts.py` `src/branchhaul/load_acceptance/eligibility.py` `src/branchhaul/load_acceptance/service.py` | `tests/test_load_acceptance.py` |
| M4 候选发现 | 在可见条目上构建倒排表，结合当前业务的第二个候选来源。 | haul | `src/branchhaul/haul_sources/contracts.py` `src/branchhaul/haul_sources/matching.py` `src/branchhaul/haul_sources/service.py` | `tests/test_haul_sources.py` |
| M5 特征兼容 | 按采样和到达双时点读取余载千克，并提供明确的目录兜底。 | observations | `src/branchhaul/truck_payload/contracts.py` `src/branchhaul/truck_payload/history.py` `src/branchhaul/truck_payload/service.py` | `tests/test_truck_payload.py` |
| M6 业务裁决 | 按照目录、匹配证据和实测信号编排符合装车规则的绿废清运车次。 | haul | `src/branchhaul/collection_assignment/contracts.py` `src/branchhaul/collection_assignment/selection.py` `src/branchhaul/collection_assignment/service.py` | `tests/test_collection_assignment.py` |
| M7 签发和回读 | 生成符合装车规则的绿废清运车次的可追溯摘要，根据实时生效版本校验反馈与回读。 | receipt、feedback | `src/branchhaul/dispatch_note/contracts.py` `src/branchhaul/dispatch_note/audit.py` `src/branchhaul/dispatch_note/service.py` | `tests/test_dispatch_note.py` |

## 边界与回归验证

| 编号 | 场景 | 常见错误 | 处理方式 | 实现 | 用例 |
|---|---|---|---|---|---|
| TRAP-19 | 同一短语有多个词条 | 解析顺序左右最终词 | 显式优先级和稳定平局规则 | `src/branchhaul/waste_intake/service.py` | `tests/test_waste_intake.py::TestGlossary::test_competing_rules_have_deterministic_priority` |
| TRAP-23 | 相邻窗口共用边界 | 边界时刻重复放行 | 按半开区间读取有效窗口 | `src/branchhaul/load_acceptance/eligibility.py` | `tests/test_load_acceptance.py::TestEligibility::test_adjacent_windows_are_half_open` |
| TRAP-26 | 两位审核员准备同一版增量 | 迟到签发覆盖新目录 | 发布时比较目录世代 | `src/branchhaul/hauler_rotas/service.py` | `tests/test_hauler_rotas.py::TestEdition::test_concurrent_review_cannot_overwrite_newer_generation` |
| TRAP-35 | 准入条件过滤全部候选 | 空候选仍计算相关性或回退旧结果 | 掩码后无结果直接返回原因 | `src/branchhaul/haul_sources/service.py` | `tests/test_service_entry.py::TestBusinessEntry::test_rollback_must_not_resurrect_suspended_result` |
| TRAP-42 | 特征已采集但请求时尚未交付 | 事后看到的读数改变历史顺序 | 同时检查采样与接收时刻 | `src/branchhaul/truck_payload/history.py` | `tests/test_truck_payload.py::TestSignal::test_future_and_late_arrival_never_enter_early_decision` |
| TRAP-43 | 可见目录为空或没有相关条目 | 空集上错误打分 | 为全过滤与无召回分别编码 | `src/branchhaul/haul_sources/service.py` | `tests/test_haul_sources.py::TestRecall::test_empty_corpus_and_zero_relevant_terms_are_distinct` |
| TRAP-45 | 混用全角标识、组合重音与符号 | 替换时偏移落在相邻词 | 每个词保留原文位置范围 | `src/branchhaul/waste_intake/phrases.py` | `tests/test_waste_intake.py::TestGlossary::test_original_offsets_with_fullwidth_and_combining_mark` |
| TRAP-50 | 两个通道原始分数尺度不同 | 原始分值较大的路线盖过其他候选 | 按名次融合并用固定输入对账 | `src/branchhaul/haul_sources/matching.py` | `tests/test_haul_sources.py::TestRecall::test_reciprocal_rank_resists_raw_score_scale` |
| TRAP-53 | 无关的长查询和当前请求混跑 | 跨请求状态影响当前分数 | 每个查询用自己的词集合与上下文 | `src/branchhaul/haul_sources/service.py` | `tests/test_haul_sources.py::TestRecall::test_prior_query_does_not_change_scores_for_current_request` |
| TRAP-54 | 更新词典、目录或权限后继续使用旧回执 | 新版本仍返回旧候选或旧证据 | 为索引键和回执绑定上游版本 | `src/branchhaul/dispatch_note/audit.py` | `tests/test_dispatch_note.py::TestReceipt::test_stale_receipt_rejected_even_on_repeat` |
| TRAP-55 | 同义词只写在绿废标签上 | 倒排表只收标题详情，俗称查询漏掉同义车次 | 标签与标题详情一同进入正文倒排语料 | `src/branchhaul/haul_sources/matching.py` | `tests/test_green_waste_recall.py::TestTagRecall::test_green_waste_tag_participates_in_body_retrieval` |
| TRAP-56 | 追问旧回执时未重申排除词 | 被排除材料凭上下文重新进入前列 | 指代词追问沿用前单 `excluded_terms` 并按子串过滤 | `src/branchhaul/waste_intake/service.py` `src/branchhaul/load_acceptance/eligibility.py` | `tests/test_conversation_editions.py::TestExclusionFollowup::test_excluded_material_does_not_resurface_on_reference_turn` |
| TRAP-57 | 单一片区换版词典 | 其余片区同号重试新增回执或读到他区叫法 | 片区 scope 隔离 + 同版本幂等 + 失败保留旧版回读 | `src/branchhaul/waste_intake/service.py` `src/branchhaul/storage.py` | `tests/test_semantic_lexicon.py::TestScopedLexicon` |
| TRAP-58 | 旧俗称被新版词典改指新叫法 | 静默换义导致前后单口径断裂 | 检索入口按 `semantic_shift_policy` 裁定，回执 `semantics` 写明版本与新旧词 | `src/branchhaul/waste_intake/service.py` `src/branchhaul/dispatch_note/audit.py` | `tests/test_conversation_editions.py::TestSemanticShiftFlow` |

版本、金额和数量均以响应中的来源数据复核。单候选倒排分数与解析式对账，放大一路分数后名次融合结果须保持稳定。
