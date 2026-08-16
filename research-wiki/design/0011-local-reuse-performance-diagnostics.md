# 0011：局部复用性能诊断与失败进度契约

## 状态

已批准。2026-08-16，项目负责人确认可以在无人值守期间按本文直接实施、验证、分析和提交；完成第一轮真实
诊断后，再依据证据进行不改变匹配语义的第二轮性能优化。本文自此冻结，后续若改变匹配语义、参数含义或
研究包络，须新建设计并用 `supersedes` 指向对应旧记录。

本文扩展 `0010` 的子阶段计时和安全失败结果，不取代其局部复用算法、schema v4、目录、数据安全和 300 秒
墙钟预算。第一轮不改变 Winnowing、seed pairing、位置链、局部对齐、区间接受、支配消除或分组结果。

## 1. 从四个无法解释的 matching 超时开始

首轮七用例实验中，`001-2`、`003-10`、`005-3` 和 `007-4` 都在 `matching` 超过 300 秒。完成运行只能提供
整个 matching 阶段的时间；虽然 `0010` 已要求局部复用记录 `stream_building`、`fingerprinting`、
`seed_chaining` 和 `alignment`，当前 manifest 的 `component_seconds` 实际为空。失败结果只保存公共阶段和
错误类型，在 staging 清理后没有匿名中间计数。

现有数量预算也不能解释计算成本：两个成功用例分别只形成 1,393 和 569 个 alignment candidate，却在
matching 使用 133.28 秒和 68.77 秒。候选窗口可以覆盖一条 chain 的完整首尾范围，而 banded alignment 的
工作量与窗口长度和 band 内动态规划格子数有关，不只与候选个数有关。位置链同样可能在 seed pair 数未超限
时检查大量邻近前驱。

因此，第一轮问题不是选择新参数或放宽时间，而是获得能够区分 stream 构建、指纹、seed 配对、串联和对齐
成本的可复核证据。

## 2. 目标与非目标

### 2.1 目标

1. 成功和失败运行都能报告 matching 内白名单子阶段耗时；
2. 失败结果保存定位性能所需的匿名累计数值，同时继续删除文本数据库、临时 seed、chain 和候选；
3. 长 stream、单个高频 posting、位置链和单次 alignment 内部都能及时检查 deadline；
4. benchmark 中一个运行失败后继续尝试已选择的其他算法和用例，最终以非零状态反映存在失败；
5. 使用同一参数重跑真实用例，区分四个 matching 超时各自停在哪个子阶段；
6. 第二轮只优化第一轮证据确认的热点，并证明规范结果不变。

### 2.2 非目标

- 不改变 300 秒、4 GiB、结果字节、seed pair 或 alignment candidate 预算；
- 不新增 `max_alignment_cells`、前驱探测上限或算法专用 block 上限；
- 不调整 `kgram_chars`、窗口、最短长度、gap、band 或编辑比例；
- 不切断、合并或重新排序 chain 和 alignment candidate；
- 不持久化原文片段、文档路径、单条 seed、chain、候选或 alignment 窗口；
- 不在第一轮解决 `002-21` 的 100,000 block 研究包络；
- 不引入并行执行、原生扩展或新依赖；
- 不修改 GovDoc-SaaS、旧实现或真实测试集。

## 3. 子阶段和计时口径

local-reuse 的 matching 依次记录以下互不重叠的墙钟子阶段：

| 子阶段 | 包含工作 |
|---|---|
| `stream_building` | 从结构化 match units 建立连续 stream 和来源映射 |
| `fingerprinting` | rolling hash 与 robust Winnowing 指纹选择 |
| `seed_pairing` | posting、pair product、context 细化和普通 seed pair 发射 |
| `seed_chaining` | 按 stream pair 串联、common seed 延伸和候选去重 |
| `alignment` | 对候选窗口执行 banded local alignment 和接受判定 |
| `region_filtering` | 双端支配消除与保留区间重叠统计 |

计时使用进程内 monotonic clock。一个子阶段正常完成或抛出预算异常时都立即累计本次耗时；失败快照还包含
当前公共阶段已经经过的时间。`component_seconds` 是诊断墙钟分解，不作为算法得分或稳定性能结论。

structured-simhash 已批准但尚未实现的 `exact_matching`、`fingerprinting` 和 `candidate_search` 不在本轮补齐，
避免扩大四个 local-reuse 超时的调查范围。

## 4. 匿名工作量计数

成功 manifest 和失败快照只允许增加以下聚合数值：

| 计数 | 口径 |
|---|---|
| `stream_chars` | 所有连续 stream 的规范化 code point 总数 |
| `fingerprint_streams_completed` | 已完成 Winnowing 的 stream 数 |
| `posting_keys_processed` | seed pairing 已完整处理的 fingerprint key 数 |
| `seed_pairs_emitted` | 已发射普通 seed pair 加 common extension pair；沿用 `0010` 口径 |
| `stream_pairs_processed` | 已完成 chaining 的 stream pair 数 |
| `chain_left_offsets_scanned` | chaining 查看的候选左端 offset 数 |
| `chain_right_offsets_scanned` | chaining 查看的候选右端 offset 数 |
| `chain_endpoint_candidates` | chaining 实际比较的可用 chain endpoint 数 |
| `chains_completed` | 已完成普通串联的 chain 数 |
| `alignment_candidates` | 去重后的候选窗口总数；成功口径不变 |
| `alignments_started` | 已开始局部对齐的候选数 |
| `alignments_completed` | 已正常返回的局部对齐候选数 |
| `alignment_cells` | 已访问的 banded 动态规划格子累计数 |
| `max_alignment_cells` | 已完成单个候选访问格子数的最大值 |
| `current_alignment_cells` | 失败时当前候选已访问的格子数；正常完成后归零 |
| `current_alignment_left_chars` | 失败时当前左窗口长度；正常完成后归零 |
| `current_alignment_right_chars` | 失败时当前右窗口长度；正常完成后归零 |

计数更新可以按固定批次上报以限制观测开销，但最终成功值必须精确。deadline 回调可以比进度上报更频繁。
这些计数只描述工程工作量，不按文档、stream、位置或文本值分组，不能用于还原客户内容。

## 5. 安全失败结果

失败目录仍然只能包含一个 `failure.json`。新失败文件使用 `schema_version: 3`，在 v2 字段外增加：

```json
{
  "elapsed_seconds": 300.0,
  "stage_seconds": {"created": 0.8, "ingesting": 1.2, "matching": 298.0},
  "component_seconds": {"stream_building": 1.0, "alignment": 290.0},
  "counts": {"alignments_started": 123, "alignment_cells": 456789},
  "sizes": {"input_bytes": 1000000},
  "peak_rss_bytes": 123456789
}
```

所有新增值必须是受控名称下的有限数值。失败文件不得包含 manifest 文档数组、摘要、路径、配置中自由字符串、
stdout/stderr、异常 repr 或原始算法对象。已有 reader 只查询 `error_type` 时继续可读。

## 6. benchmark 连续执行

当前 benchmark 在首个失败后立即返回，导致同一命令后续算法和用例未尝试。新行为为：

1. 每个子进程仍独立运行和发布成功或失败目录；
2. 失败时读取受控 `failure.json`，在日志和汇总中记录其安全诊断字段；
3. 继续剩余算法、轮次和用例；
4. 全部完成后，只要任一运行失败，进程最终返回 `1`；全部成功返回 `0`；
5. benchmark summary 更新为 schema v2，成功记录增加 `component_seconds`，失败记录增加第 5 节安全字段。

这只改变研究调度和报告完整性，不让一套算法失败污染另一套算法的结果，也不把失败运行当作空成功结果。

## 7. 实施顺序

1. `telemetry.py` 建立组件计时、活跃阶段快照和失败安全字段；
2. `alignment.py`、`winnowing.py`、`local_stream.py` 在长循环中接受 deadline 回调；
3. `local_reuse.py` 分阶段计时并累计第 4 节工作量；
4. `pipeline.py` 接入 stream 计时、进度和失败快照；
5. `benchmark.py` 连续执行并保存安全诊断；
6. `viewer/catalog.py` 扩展成功 manifest 的计数和子阶段白名单；
7. 增加合成测试并运行现有 Python、前端和文档镜像检查；
8. 先复测两个成功用例，再在 tmux 中对四个 matching 超时用例各运行一次；
9. 汇总证据并更新当前说明、运行指南和根 README；
10. 提交第一轮后，只优化耗时证据确认的热点。

## 8. 验收条件

1. 合成 local-reuse 的 match regions、metric 和 alignment ops 在接入观测前后不变；
2. 成功 manifest 的六个 local-reuse 子阶段都有非负有限耗时；
3. alignment 中触发的合成 deadline 失败只留下一个不含输入文本和路径的 failure v3；
4. 对齐在单个长候选内部定期检查 deadline，不能等到第 100 个候选才响应；
5. chaining 的三个扫描计数在确定性合成输入上可复算，且不改变 brute-force 等价测试；
6. benchmark 合成测试证明中间失败后仍运行后续任务，并最终返回非零；
7. `004-2`、`006-3` 使用原参数成功，匿名规范结果与首轮结果一致；
8. 四个原 matching 超时用例分别留下完整安全诊断，能够定位最后子阶段和累计工作量；
9. Python 测试、前端测试、前端构建和协作文档镜像检查通过；
10. Git 不包含客户原文、路径、真实 manifest、SQLite、日志或大型中间产物。

## 9. 第二轮优化门槛

第一轮提交后，根据四个失败用例与两个成功用例的同口径数据选择一个首要热点：

- 若 `alignment` 占成功 matching 的主要时间，且失败时 alignment cells 持续增长，先用连续数组替代逐格
  Python dict，保持评分、tie-break 和规范 ops 不变；
- 若 `seed_chaining` 主导且 endpoint 扫描远高于 seed pair，优化范围查询数据结构但保持选链定义；
- 若 `stream_building` 主导，按 `0010` 已批准的有序 run 压缩逐字符来源映射；
- 若 `fingerprinting` 主导，将 rolling hash 改为流式选择，但选中指纹序列必须完全相同。

第二轮不得同时改多个未经证实的热点。先用独立小规模 oracle 和冻结合成集证明等价，再重跑真实用例。若等价
实现优化后仍不能满足 300 秒，seed 锚定扩展、新工作量硬预算、参数调整和 `002-21` 包络拆分须另写 design，
不能以“性能优化”名义改变 `0010` 的算法定义。
