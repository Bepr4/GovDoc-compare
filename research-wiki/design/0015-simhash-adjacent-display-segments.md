# 0015：SimHash 严格相邻匹配片段展示

## 状态

已批准。2026-08-19，项目负责人批准：`structured-simhash` 结果先固定左右文档，再把两侧严格相邻、
顺序一致、category 与 unit kind 相同的行级证据组织成只读展示片段；原始 group、证据和计数全部保留。
本文自此冻结。

本文若获批准，只扩展 `0005-local-result-viewer.md` 的逐组浏览方式。`0005` 继续保留为当时的批准记录，
现有 `result.sqlite3`、manifest 和历史实验结果不得修改或迁移。

## 1. 当前问题不是匹配不足，而是行级结果太碎

`structured-simhash` 把完整正文块或表格行作为匹配单元。连续复制的一段内容因此可能形成很多相邻的
exact 或 similar 组，查看器却为每个组单独显示一个框。研究者需要反复切换，才能判断这些行原本属于
同一个连续片段。

本轮目标是在最后的展示阶段，把两份文档中严格相邻、顺序一致、关系类别一致的行级证据组织成一个
“匹配片段”。片段中的每个单元仍能展开到原始 group、occurrence 和 SimHash 证据。

本轮不以减少算法计算量、SQLite 体积或规范 group 数为目标。展示框是否显著减少必须通过真实结果度量，
不能在实现前写成既成结论。

## 2. 已确认边界

1. 只合并严格相邻的匹配单元，不允许跨过一行、一个被过滤块或其他中间内容；
2. `exact` 只与 `exact` 合并，`similar` 只与 `similar` 合并；
3. 正文只与正文合并，表格行只与表格行合并；
4. 两侧文档都必须连续且方向一致，只在一侧相邻不能合并；
5. 底层逐单元 group、occurrence 和 evidence 保留，展示片段只引用原证据；
6. 原始 `exact_groups`、`similar_groups` 和 manifest 计数不改名、不覆盖。

## 3. 方案比较

| 方案 | 优点 | 主要问题 | 判断 |
|---|---|---|---|
| 前端按当前列表顺序拼卡片 | 实现最少 | 列表按长度、文档数或距离排序，不代表原文相邻；分页后结果还会变化 | 否决 |
| 改写 pipeline，把多行重新合成一个 canonical item | 能直接减少 group 数 | 改变 exact/SimHash 输入、分组和指标口径，旧证据无法逐行复核 | 否决 |
| 对全部文档生成全局片段 | 页面无需先选文档 | 一个组可含多文档、多成员和重复位置，“相邻”没有唯一的两侧关系 | 否决 |
| 先固定左右文档，再从现有证据派生严格相邻片段 | 两侧位置和证据明确；不改算法结果；多文档含义稳定 | 查看 N 文档结果前需要选择文档对 | **推荐** |

本轮采用推荐方案。两文档用例只有一个文档对，可以直接进入片段列表；N 文档用例先选择两个不同的匿名
文档，再计算并显示该文档对的片段。文档顺序固定为左、右两侧，切换顺序不应改变可见关系集合。

## 4. 原子关系

展示合并不直接连接两个 group，而是先在已选文档对中建立可复核的“原子关系”。一个原子关系引用左右各
一个 occurrence，并引用其所属 group；similar 还必须引用一条直接证据边。

### 4.1 Exact 原子关系

左右 occurrence 属于同一个 exact group，即构成 exact 原子关系。相同 canonical 文本在任一文档中多次出现时，
每个位置仍保留；展示层不能擅自选择一个位置代表全部位置。

### 4.2 Similar 原子关系

左右 occurrence 所属 item 之间必须存在当前 similar group 保存的代表直连 `simhash_hamming` evidence edge。
两个非代表成员即使位于同一 star group，只要它们之间没有直接 evidence edge，就不能在展示层伪造成一对
相似文本。

一个 similar 原子关系继续使用原 edge 的 Hamming distance 和 threshold。展示层不得拼接文本后重新计算
SimHash，也不得把多行距离平均成新的相似度。

## 5. “严格相邻”的唯一口径

定义同一文档中的 `source_adjacent(previous, next)`：

```text
如果两者都是 prose：
    next.source_block_index == previous.source_block_index + 1

如果两者都是 table_row：
    next.source_block_id == previous.source_block_id
    且 next.source_unit_index == previous.source_unit_index + 1

其他情况：
    false
```

因此以下边界都会中断片段：

- 正文与表格之间切换；
- 两张独立表格之间切换，即使它们在 Markdown 中紧邻；
- 表格中间存在未参与匹配的短行、空行或无法恢复的行；
- 正文中间存在页码、版式噪声、非正文、解析失败块或未参与匹配的短块；
- 任一侧 occurrence 的来源位置缺失或结构类型无法确认。

两个连续原子关系只有同时满足以下条件才能接入同一片段：

1. category 相同；
2. 左侧两个 occurrence 满足 `source_adjacent`；
3. 右侧两个 occurrence 满足 `source_adjacent`；
4. 左右顺序均向前，不允许交叉或倒序；
5. unit kind 相同。

片段向前、向后都不能再接入满足条件的原子关系时，才是最大严格相邻片段。长度为一个原子关系的结果仍作为
单项展示框保留，不能因无法合并而消失。

## 6. 重复位置与展示身份

同一文本或同一连续序列可能在一份文档中重复出现。展示层先按 occurrence 位置生成最大片段，再按证据身份
合并重复展示：

- exact 片段身份是有序 group ID 序列；
- similar 片段身份是有序的 `(group_id, left_item_id, right_item_id, edge_id)` 序列；
- category 和 unit kind 始终属于身份的一部分；
- 证据身份相同但来源位置不同的片段显示为一个框，框内提供多组左右位置切换；
- 证据身份不同的片段不得仅因拼接文本相同而合并。

这种去重减少的是重复展示框，不丢弃 occurrence。一个原始 group 可能在不同的最大序列中出现，因此展示片段数
通常会下降，但不承诺在每个文档对中都严格小于原始 group 数。

## 7. 计数、距离和文字展示

页面明确区分两套计数：

- “原始 Exact/Similar 组”：继续读取 manifest 和规范 SQLite，口径不变；
- “当前文档对的 Exact/Similar 片段”：由只读展示层按本文规则派生。

Exact/Similar 页签显示当前文档对的片段数，运行概要继续显示原始组数。不得用片段数覆盖 manifest 字段，
benchmark 和算法横向比较也继续使用原始组数。

一个片段在左右两侧按原始单元边界逐行展示，外层使用一个共同展示框。单元之间使用明确换行和轻量分隔，
不能把拼接结果写回 strings，也不能声称它是新的 canonical text。

Similar 片段顶部只显示：

- 单元数量；
- 每个单元原始 Hamming distance；
- 片段内最大 Hamming distance，明确标为“最差单元距离”。

最大值只用于快速发现片段中最弱的一行，不是新的算法 metric。每个单元可展开查看 group ID、左右文本、
occurrence、source span、distance 和 threshold。

## 8. 只读实现边界

片段是查看器派生视图，不新增 result schema，不修改或旁路写入 `result.sqlite3`，也不生成包含客户文本的静态
HTML、JSON 或 SQLite sidecar。首轮只对当前 `structured-simhash` schema v4 结果启用；`local-reuse`、
`hybrid-table-prose` 和历史 v1-v3 继续使用现有逐组视图。

查看器新增按文档对读取片段的只读 API。服务端只查询选定文档对涉及的 group、item、occurrence 和 edge，
在内存中构造稳定片段索引；切换文档对时释放上一份索引，避免 N 文档场景无界缓存全部组合。任何索引构建
失败都只能使当前片段视图报错，不能修改结果库或把不完整片段当成完整计数。

原始 group API 和 group ID 精确跳转继续保留，作为逐行复核和诊断入口。片段详情必须能从每个单元回到该入口。

## 9. 稳定排序与分页

片段 ID 由 category、unit kind、左右匿名 document ID 和第 6 节的证据身份确定性派生，不包含文件名、路径或
客户文本。相同输入和结果库重复打开时 ID 不变。

默认排序按左侧最早 source block、source unit、右侧最早 source block、source unit、片段 ID，直接反映左文档
阅读顺序。另保留按片段总字符数和 Similar 最差单元距离排序；任何排序都以片段 ID 作为最终 tie-breaker。

片段清单继续分页，单页最大 100。重复位置组合也必须分页，不能把同一序列的全部位置笛卡尔积一次传给浏览器。
筛选中的最小长度改为片段左右规范文本总字符数的较小值；文档对已经固定，因此片段视图不再提供“最少文档”
筛选。原始组视图保留既有筛选含义。

## 10. 非目标

- 不调整 SimHash bigram、指纹位数、Hamming 阈值或 MIH；
- 不把 exact 与 similar 混合成一个片段；
- 不允许跨正文/表格、跨表或跳过中间单元；
- 不计算拼接文本的新 SimHash、编辑距离或统一相似度；
- 不改变算法版本、结果 schema、manifest、原始组 ID 或历史结果；
- 不把本研究查看器的片段 API 直接声明为 GovDoc-SaaS 产品契约；
- 不在本轮支持 `hybrid-table-prose` 的表格分支或 local-reuse 结果。

## 11. 实施顺序

批准后按以下顺序实施：

1. 在独立纯函数模块中定义原子关系、来源相邻判断、最大片段和重复位置归并；
2. 为 exact、similar、重复位置、顺序交叉、结构边界和缺失证据编写合成测试；
3. `viewer/queries.py` 和 `viewer/server.py` 增加当前文档对的片段清单、详情和位置分页；
4. `viewer-ui/` 增加左右文档选择、片段计数、单框多行展示和逐单元证据入口；
5. 保留原始组视图，并完成 API、组件、只读和兼容测试；
6. 使用一个已完成的小型真实 structured-simhash 结果做只读 smoke，前后校验结果库摘要不变；
7. 新鲜运行全量 Python 测试、前端测试、前端构建和协作文档检查；
8. 根据真实度量更新 README、当前算法说明和查看器 guide，不把框数下降解释为匹配质量提升。

## 12. 验收条件

1. 两份文档中连续三项 exact 只显示为一个三单元 Exact 片段；
2. 连续三项 similar 且每项都有左右直接证据，只显示为一个三单元 Similar 片段；
3. 任一侧中间插入未匹配 prose block 时，片段在该位置断开；
4. 同一表格内连续行可合并，跨两个 table source block 不合并；
5. prose 与 table_row 紧邻时仍分成两个片段；
6. exact 与 similar 交替时分别形成片段，不跨 category；
7. 左侧连续但右侧有间隔、倒序或交叉时不合并；
8. star group 的两个非代表成员之间没有直连 edge 时，不产生 Similar 原子关系；
9. 相同证据序列在多处重复时只显示一个框，全部左右位置仍可分页访问；
10. 单项结果保留，原始 group 和 occurrence 均能从片段详情访问；
11. 片段计数不会覆盖 manifest 原始 exact/similar 组数；
12. v1-v3、local-reuse 和 hybrid 结果继续按原方式打开；
13. 片段构建前后 `result.sqlite3` 文件摘要完全一致；
14. Python 全量测试、前端测试、前端构建和协作文档镜像检查通过；
15. Git 不包含客户原文、真实结果库、文件名、路径、日志或大型派生产物。

## 13. 待批准选择

项目负责人批准本文时，需要同时确认：

1. 片段是展示层派生结果，原始算法 group、证据和计数全部保留；
2. N 文档结果先固定左右文档对，再定义相邻和片段；
3. exact/similar、prose/table_row 分别合并，任何类别或类型变化都断开；
4. prose 只允许相邻 source block，表格只允许同一 table source block 内相邻行，所有中间内容都会断开；
5. Similar 每个单元必须有选定左右 item 之间的直接 SimHash edge，不能借 star group 传递展示；
6. 重复证据序列合成一个框，但全部来源位置保留并分页；
7. 页签显示当前文档对的片段数，运行概要保留规范原始组数；
8. 首轮只支持当前 structured-simhash schema v4，不顺带改变 hybrid、local-reuse 或历史结果。
