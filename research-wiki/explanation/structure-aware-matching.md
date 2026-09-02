# 三套文书匹配算法怎样共存

> **更新触发点。** 修改 mdpolish profile、结构预处理、任一算法的匹配语义、分组、schema v4/v5/v6、运行目录、预算执行机制或
> 性能诊断口径时，
> 必须在同一变更中更新本文；参数和表结构以代码与测试为权威。

同一批文书现在可以回答两类不同问题：`structured-simhash` 判断完整段落或表格行是否相似，
`local-reuse` 不依赖段落边界，寻找两份连续正文中复用过的局部区间，并保存可以直接高亮的编辑操作。
前两种算法仍可独立复现；`hybrid-table-prose` 在一次运行中把完整表格行交给 SimHash、连续正文交给
local-reuse。融合只发生在结果库中，两种 metric 不会被伪装成同一种“距离”。

本文描述研究仓库已经实现的机制，不是 GovDoc-SaaS 的产品契约。选择和代价见
`../design/0010-local-reuse-and-multi-algorithm-results.md`、
`../design/0013-prose-local-reuse-scope.md` 和
`../design/0014-hybrid-table-prose-algorithm.md`。SimHash 查看器的严格相邻展示规则见
`../design/0015-simhash-adjacent-display-segments.md`、
`../design/0016-simhash-group-sequence-evidence-tracks.md` 和
`../design/0017-simhash-segment-type-boundary-correction.md`。case 级清洗、bundle 复用和原文位置映射见
`../design/0020-integrate-mdpolish-govdoc-preprocessing.md`。

## 1. 共同外壳和分叉位置

```mermaid
flowchart LR
    A[只读 Markdown] --> P{preprocessing profile}
    P -->|none| B[结构识别]
    P -->|govdoc-v1，仅一次| Q[不可变 prepared bundle]
    Q --> B
    B --> C[source blocks]
    B --> D[正文 / 表格行 match units]
    D --> E{显式算法}
    E -->|structured-simhash| F[完整 unit exact + SimHash / MIH]
    E -->|local-reuse| G[显式 all / prose stream + Winnowing]
    E -->|hybrid-table-prose| L[table row → SimHash<br/>prose → local-reuse]
    G --> H[位置链 + 有界局部对齐]
    F --> I[代表中心分组]
    H --> I
    L --> M[schema v5 / v6 SQLite]
    C --> J[schema v4 / v5 / v6 SQLite]
    I --> J
    M --> K[v1-v6 只读查看器]
    J --> K
```

公共外壳负责输入安全、资源预算、原子发布、匿名 manifest 和 source block 存储。算法参数使用 tagged config
分开校验；一次运行只接收一个 config。融合 config 内部再明确分成 `table` 和 `prose`，后者范围固定为
`prose`。成功结果只进入与算法同名的父目录，失败时删除文本数据库和临时边，
只留下不含原文的 `failure.json`。失败 schema v3 还保存白名单子阶段耗时、匿名累计工作量和峰值 RSS，不能
保存路径、文本、单条 seed、chain 或 alignment 窗口。

## 2. 共用结构预处理

Compare 入口必须显式选择 profile：

- `none` 直接读取只读 Markdown，用于复现清洗迁移前的结果；
- `govdoc-v1` 先对一个完整 case 运行一次 mdpolish 0.7.0，原子发布内容寻址的 prepared bundle，之后所有算法和重复轮次只读同一 bundle，不再运行 Modifier。

`govdoc-v1` 的固定顺序是 M05 → M17(v2) → M18c(v2) → M18b(v2) → M18a(v2) → M18d → M11 → M19 → M07。
bundle ID 同时绑定 case、原文摘要、profile、Modifier 身份和本仓清洗实现；已有 bundle 只有在 manifest、清洗后文件、
SQLite provenance 和源码身份全部验证通过后才可复用。清洗后的完整 Markdown 每份只在 bundle 中保存一次，
bundle 位于 `experiments/prepared/govdoc-v1/`，被 Git 忽略且不自动删除。

每份清洗文档同时保存紧凑 source map。删除型 Modifier 会在原文坐标中留下缺口；M19/M07 只允许把 `\\x`
还原成 `x`，映射到原反斜杠后的字符。schema v6 中算法位置以清洗后 Markdown 为主坐标，并提供一个或多个原文
区间；查看器显示“清洗后 → 原文”，不会把两套坐标混成一个 `start/end`。

prepared bundle 之后仍执行原有的结构识别和算法内规范化。两者职责不同：mdpolish 删除已批准的文档污染，
下面这层负责把输入解释为 Compare 的正文、表格和上下文结构。

普通 Markdown 仍按空行形成 source block。HTML 表格和 Markdown 管道表格识别为硬边界；边界可确定的残缺
HTML 表格先恢复行结构，无法确定归属的表格内容不参与匹配。页码、版式噪声、非正文和解析失败块只保留为
上下文，不产生 match unit。

正文经过既有 Markdown 清理和空白规范化。表格按行提取可见单元格文本，HTML 标签本身不参与 fingerprint。
每个 unit 保留回到原始 Markdown code-point 区间的来源信息。

`structured-simhash` 继续使用统一 8 字门槛，并负责完整段落和完整表格行。`local-reuse` 在结构识别时保留
非空短正文，以便相邻短段合并后形成足够长的连续区间；最终是否成立由它自己的 `min_match_chars` 判断。
表格 source block 始终保留为上下文，但是否建立表格行 stream 由显式 `stream_scope` 决定。

## 3. `structured-simhash`

这条路线保持已批准的结构感知候选语义：

1. 相同 canonical text 跨至少两个文档时形成 exact item；
2. 其余 unit 每种 canonical text 只计算一次兼容 64-bit 字符 bigram SimHash；
3. 四分区 MIH 完整召回阈值内候选，再重新计算完整 Hamming 距离验真；
4. 临时完整边图经确定性 star partition 分组，永久结果只保存代表到每个非代表成员的直接证据。

迁移到 v4 后，fingerprint 仍是临时计算对象，不写入规范结果。证据写成方向为 `lower` 的
`simhash_hamming` metric；算法 validator 从 item 文本重算 SimHash 和 Hamming，防止持久化数值被篡改。

### 3.1 查看器怎样把逐行结果组织成片段

这一步只发生在只读查看器，不改变 SimHash 输入、分组或 SQLite。schema v4 `structured-simhash` 结果先固定
有序左右文档对，再从现有 occurrence 和 direct edge 派生两侧都严格相邻的最大链：正文要求 source block
序号连续；表格行要求属于同一个 source block 且行号连续。exact/similar、正文/表格或任一侧顺序变化都会断开。
左右来源类型不同的关系只保留为 `mixed` 单项，不参与相邻合并。

展示结构有三层：

1. 外层片段按有序 group ID 序列组织，回答“连续的是哪些原始组”；
2. Similar 片段内按有序的左右 item 和 direct edge 序列分成证据轨道，回答“哪套直接关系证明它们相似”；
3. 同一轨道在不同来源位置重复出现时，位置全部保留并分页。

Exact 没有多套 direct edge，因此每个外框只有一条轨道。逐行 group、item、edge、Hamming distance、threshold、
occurrence 和 source span 都能继续复核；外框数不会覆盖 manifest 的原始组数。真实只读守恒结果见
`../reference/simhash-display-segments-2026-08-19.md`。

位置派生不会把左右重复 occurrence 的笛卡尔积作为宽 SQL 行或 `DisplayAtom` 全量存入内存。查看器分别读取
unique occurrence、item-pair direct relation 和关系文本；每侧按正文/表格的既有相邻规则建立 previous/next
指针，再流式走访关系格并只保留外框、轨道、精确 location_count 和最早位置。位置详情按页重新枚举目标轨道，
只为当前页补查 source span；同一页在当前文档对内有界缓存，切换文档对时释放。当前走链安全包络是 2000 万格，
超限明确报错。`001-2` Exact 的 5,500,467 格已经可派生；首次最深页仍可能因扫描 offset 出现秒级延迟。
等价性和性能边界见 `../reference/simhash-lazy-location-derivation-2026-08-19.md`。

## 4. `local-reuse`

### 4.1 连续文本流

相邻的 prose match units 用一个规范空格连成连续流，所以匹配区间可以跨多个 Markdown 段落。遇到表格、
被排除的结构块或文档边界立即断开。design `0013` 要求新运行显式选择 stream 范围：

- `stream_scope=prose` 是正文候选，只构建连续正文 stream；表格仍切断前后正文，但不进入指纹和对齐；
- `stream_scope=all` 用于复现历史基线，每个表格行仍是独立 stream，并允许历史上的跨类型候选。

因此表格查重没有被取消：`structured-simhash` 继续输出完整正文单元和表格行的 exact/SimHash 结果；正文候选把
`local-reuse` 集中在跨段复制和局部增删改。第三种算法把这两项职责放进一次原子运行，但不建立
table-prose 候选、证据边或分组。

流中字符带有回到 source block 和原始 Markdown offset 的映射。一个 occurrence 因此可以包含多个有序
source spans，查看器可把匹配区间和原始上下文分开显示。

### 4.2 指纹和高频内容

文本先产生固定字符长度的 64-bit rolling hashes，再用 robust Winnowing 选择局部最小值。相同指纹的 postings
按文档和位置记录。普通 key 枚举完整跨文档组合；高频 key 不直接展开笛卡尔积，而是用相邻已选指纹及相对
间距构造 context key 再分桶。

仍超过单 key 预算的桶标为 common seed。common seed 不能单独发起位置链；已有非 common seed 确立相对
对角线后，才使用排序位置和二分查找在预期对角线附近延伸。这样保留套话对已建立区间的帮助，同时接受
“完全由 common seed 构成的复用区间可能漏掉”的已批准代价。

manifest 分开记录 `seed_pair_upper_bound`、`context_seed_pair_upper_bound`、common key/occurrence、common
延伸次数和 `seed_pairs_emitted`。common 延伸形成的实际 pair 也计入后者和 `max_seed_pairs`，未物化的理论组合
不计入预算。

### 4.3 位置链和规范 diff

seed pair 只有在两端位置都向前、间距和对角漂移都在配置范围内时才连成链。链的包络进入 banded
Smith-Waterman 局部编辑对齐；区间长度和编辑比例同时通过后才成为结果。被更长、更优区间双端包含的候选
会被去重；保留下来的结果若在任一侧仍与其他结果相交，manifest 以 `overlapping_regions` 记录涉及的结果数，
不把它们误当成互斥区间。

对齐器只保留前一行和当前行的连续分数数组，每个 band 格子的回溯方向用一个字节保存。这是对原有
Python dict 分数行和字符串回溯表的等价存储优化；评分、`diag > delete > insert > stop` 的 tie-break、
最优结束格子和规范 alignment ops 都不变。

对齐产生连续覆盖两端 item 文本的 `equal/replace/insert/delete` 操作。主要 metric 是方向为 `lower` 的
`edit_ratio`，同时记录编辑数、两端长度、相同字符数和 coverage。算法 validator 检查操作连续性、文本语义、
编辑数和比例；浏览器只渲染这些规范操作，不重新运行另一套 diff。

### 4.4 性能成本怎样解释

local-reuse 将 matching 记录为 `stream_building`、`fingerprinting`、`seed_pairing`、`seed_chaining`、
`alignment` 和 `region_filtering` 六个互不重叠的墙钟子阶段。alignment candidate 数只表示窗口数量，不能代表
实际动态规划工作量：每个窗口访问的格子数还取决于左右窗口长度、预期 diagonal 和 band 宽度。

运行因此累计 `alignment_cells`，并记录已开始/完成候选、最大单候选格子数和超时时当前候选的窗口长度。
chaining 同时记录扫描的左右 offset 和实际 endpoint candidate。数量预算回答“是否越过研究包络”，这些
工作量计数回答“预算以内为什么仍然慢”，二者不能互相替代。2026-08-16 的真实诊断结果见
`../reference/local-reuse-performance-diagnostics-2026-08-16.md`。同日的第二轮等价存储优化将对齐器单核吞吐提高约
7 倍，但 `001/003/007` 的总 DP 工作量仍然超过 300 秒包络，不能因工程常数下降而省略工作量边界。

2026-08-17 的无墙钟与结果字节上限实验还暴露了旧支配消除的热点。旧实现让每个接受区间查看所有已保留
区间，即使两者属于不同 stream pair、绝不可能互相包含；`001-2`、`002-21` 的 `region_filtering` 因此分别
使用 214.38 和 292.73 秒，完整结果见
`../reference/local-reuse-unbounded-full-run-2026-08-17.md`。

当前实现先按 `(left_stream, right_stream)` 分桶，只在同一 stream pair 内执行原有的双侧包含和 metric
判断，保留顺序和结果语义不变。固定 5,000 个互不相关 stream pair 的单次合成微基准从 0.639 秒降至
0.004 秒；这只证明消除了跨 pair 的无效扫描，单个 pair 内仍可能平方退化。2026-08-19 的三个真实
`prose` 默认预算运行包含该实现，但 `001/002` 在进入 region filtering 前已经超时。随后只取消墙钟限制的
补跑中，`001-2` 的 31,422 个接受区间只使用 0.12 秒，`002-21` 的 19,075 个接受区间只使用 0.08 秒，
region filtering 已不再是当前正文路线的热点。由于 stream 范围和接受区间数量也同时改变，这不是与历史
`all` 结果的受控加速比，仍不能把微基准比例直接当成真实加速比。

同一轮 `prose` 实验确认了两个独立事实。第一，表格范围确实是来源映射热点：`002-21` 的 stream building
从历史 `all` 的 162.53 秒降到 4.41 秒，alignment candidate 也从 175,893 降到 51,401。第二，正文候选
本身仍会爆炸：`001-2`、`002-21` 都在默认 300 秒超时，alignment 分别已使用 288.12 和 266.16 秒。
`006-3` 则在 11.65 秒完成，得到 88 个正文组。完整计数和兼容性检查见
`../reference/local-reuse-prose-scope-2026-08-19.md`。因此当前职责拆分是“表格整行交给 SimHash、正文局部
复用交给 local-reuse”，不是“正文局部复用的性能问题已经解决”。只取消墙钟限制后，`001-2` 在
548.75 秒完成并得到 294 个正文组；`002-21` 在 961.36 秒完成算法计算并得到 4,882 个正文组，但最终结果
122,929,152 B 超过默认 100 MiB 预算，没有发布数据库。

## 5. `hybrid-table-prose`

融合算法只解析一次输入。解析阶段保留短 prose，随后按 `MatchUnit.unit_kind` 分流：只有 canonical 长度至少
8 字的 `table_row` 进入 exact、SimHash 和 MIH；只有 prose source block 进入连续正文 stream。表格 source
block 是硬边界，表格前后的正文属于两个 stream，seed chain 和候选窗口都不能跨越它。

两个分支分别建立组，ID 使用 `table-exact-*`、`table-similar-*`、`prose-exact-*` 和
`prose-similar-*`。表格 similar 只保存 `simhash_hamming`，正文 similar 只保存 `edit_ratio` 和完整
alignment ops。manifest 同时保存分支计数、总计数以及 `table_*`、`prose_*` 耗时；总 exact、similar 和
永久证据边必须等于两个分支之和。

表格分支完成后会关闭并删除临时边库，再启动正文分支，所以两者共享同一临时空间上限而不叠加占用。任一分支、
共同 validator、结果字节或页面预算失败，整个 staging 目录都会删除；不存在“表格成功、正文失败”的残缺发布。

2026-08-19 的真实 `001/002/006` 实验确认，融合没有改变正文分支的规范结果，也没有消除正文性能热点。
`006-3` 默认预算内 11.66 秒完成；`001-2`、`002-21` 的完整诊断运行中，表格分支分别只用 3.03 和
19.58 秒，正文分支仍用 611.52 和 941.34 秒。`002-21` 的 7,487 个表格 similar 组还表明完整行 SimHash
会保留大量表格模板相似关系，是否有复核价值必须另做标注，不能由组数判断。完整匿名证据见
`../reference/hybrid-table-prose-real-cases-2026-08-19.md`。

## 6. schema v4/v5/v6 和分组不变量

v4 用共同的 `match_items → occurrences → occurrence_spans` 表达完整 unit 和变长局部区间。
`match_groups/group_members` 表达 exact 或 similar；`evidence_edges/edge_metrics/group_evidence` 表达带方向的
算法 metric；`alignment_ops` 只在局部复用证据中出现。

公共 validator 至少保证：

- exact group 只有一个去重 item，且 occurrence 跨至少两个文档；
- similar group 至少两个 item，代表属于成员，每个非代表成员都有一条代表直连证据；
- 每个持久化 match item 恰好属于一个 group，计算中没有成组的 item 会在发布前删除；
- 每条证据存在跨文档 occurrence，且按 `lower/higher` 方向通过阈值；
- source block、跨块 spans、字符串摘要和 SQLite 外键一致。

融合算法写 schema v5，前两种算法继续写 v4。v5 只把 match item 的文本身份从全局 canonical 唯一改为
`(item_kind, canonical)` 唯一，因此同一文字可以分别成为表格 item 和正文 item，字符串本身仍全局去重。
v5 还强制组和证据边两端 item kind 一致：structured item 只能来自已识别表格行，aligned item 的全部 spans
只能来自 prose；SimHash edge 不能有 alignment ops，local edge 必须有完整 alignment ops。

上面的 v4/v5 规则只适用于 `preprocessing_profile=none`。三种算法消费 `govdoc-v1` bundle 时都写 schema v6：
算法证据结构沿用各自的 v4/v5 语义，另外保存唯一 preprocessing identity、当前 case 的文档身份、九个
Modifier 的顺序与计数，以及清洗后区间到原文区间的映射。manifest 对每份文档显式区分 `original_*` 和
`prepared_*` 字段，不再用含义不清的 `sha256`。

删除未成组 item 后，writer 先截断 WAL、切回 DELETE journal，再执行 `VACUUM` 压实主库。有限结果字节预算只读取
压实后的最终 `result.sqlite3` 物理大小，不能把 SQLite freelist 中已删除记录占用的空闲页算成规范结果。
design `0012` 允许研究命令显式把 `timeout_seconds` 和 `max_result_bytes` 设为 `null`；此时仍然压实、校验并记录
实际结果字节，只跳过对应预算失败。该能力不改变默认的 300 秒和动态/100 MiB 结果包络。

历史 v1-v5 数据不迁移。查看器保留显式 legacy、v4、v5 和 v6 reader；v6 缺少完整 preprocessing provenance
会被拒绝，未知 v7 也拒绝。

## 7. 运行身份和适用边界

新结果位于：

```text
experiments/results/
├── structured-simhash/<run>/
├── local-reuse/<run>/
└── hybrid-table-prose/<run>/
```

同一输入的 sibling 运行共享匿名 `comparison_id`。查看器只有在 comparison ID、case ID、文档摘要集合、
preprocessing profile 和 bundle ID 都一致时才提供算法切换；原文运行和清洗运行不会误连，不按文件名或时间猜测。

三条路线当前都只是研究候选。SimHash 适合完整结构单元的相似关系；局部复用适合跨段落复制、局部增删改的
证据定位。Winnowing 不保证召回深度改写、密集 OCR 错误或完全 common-seed 区间。未完成律师双轴标注前，
运行成功和候选数量不能解释为“精度更高”或“应替换另一算法”。

批量 benchmark 中一个运行失败后会继续尝试已选择的其他算法和用例，全部结束后只要存在失败就返回非零。
失败记录不是空结果，也不能与完成运行形成可切换 sibling。
