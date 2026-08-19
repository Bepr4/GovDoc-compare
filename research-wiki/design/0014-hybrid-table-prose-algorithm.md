# 0014：表格 SimHash 与正文局部复用的独立融合算法

## 状态

已批准。2026-08-19，项目负责人明确同意新增独立第三种算法：现有 `structured-simhash` 和 `local-reuse`
继续作为两条可独立运行的研究基线；新增 `hybrid-table-prose` 路线，在一次运行中把已识别表格行交给
SimHash，把连续正文交给 local-reuse，并发布一个完整结果库。本文自此冻结。

本文若获批准，只取代 `0010` 中“不在一个运行中同时包含两类算法证据”和 `0013` 中“本轮不合并结果库”的
决定。两份旧设计继续作为当时决策记录保留；现有两个算法的身份、配置、输出和历史结果不得因此改变。

## 1. 要解决的不是页面切换，而是一份完整结果

`0013` 已经证明：`local-reuse=prose` 能去掉大量表格局部结果，但它的单独结果只含正文。表格查重能力仍在
`structured-simhash` 中，却位于另一份运行和数据库。研究者查看正文结果时看不到表格结果，查看 SimHash
结果时又会同时看到完整正文段落，不能把任一份称为“表格用 SimHash、正文用局部复用”的完整候选。

第三种算法需要同时满足：

1. 一次输入解析、一次运行身份、一个 manifest 和一个规范 SQLite；
2. 只有完整表格行进入 SimHash，普通正文不进入该分支；
3. 只有连续正文进入 Winnowing、位置链和局部编辑对齐，表格仍是硬边界；
4. 两类结果共同发布和查看，但不建立 table-prose 证据边，也不把 Hamming 与 edit ratio 合成一个分数；
5. `structured-simhash`、`local-reuse` 仍能独立运行，用于复现基线和评价每个分支。

本文不改进表格匹配本身。表格分支仍使用当前按完整行提取的 SimHash；单元格对齐、模板/内容分层和表格级
序列关系属于后续独立研究问题，不能混入本轮后无法判断融合是否正确。

## 2. 方案比较

| 方案 | 优点 | 主要问题 | 判断 |
|---|---|---|---|
| 查看器临时并排两份现有数据库 | 实现最少 | 不是第三种算法；两边可能参数、状态或输入不一致；无法原子发布 | 否决 |
| 先完整运行两种算法，再把数据库复制合并 | 可复用现有入口 | 重复解析和正文 SimHash；主键、字符串和分组冲突；失败清理复杂 | 否决 |
| 新增一等算法，解析一次后按结构标签分流 | 身份、预算和结果完整；不做无用正文 SimHash | 需要显式混合证据 validator，并解决 schema 冲突 | **采用** |

第三种算法复用两个算法核心，不通过 subprocess 启动两次现有 CLI，也不读取已有实验目录作为输入。已有结果
是否存在不影响新运行；一次新运行的证据必须全部由当前输入、配置和实现重新产生。

## 3. 匹配流程和结构边界

```mermaid
flowchart TD
    A[只读 Markdown] --> B[结构解析一次]
    B --> C{MatchUnit.unit_kind}
    C -->|table_row| D[完整表格行 exact + SimHash / MIH]
    C -->|prose| E[连续 prose stream]
    E --> F[Winnowing + seed chain + 局部对齐]
    C -->|噪声或解析失败| G[只保存 source block 上下文]
    D --> H[table 组和 SimHash 证据]
    F --> I[prose 组和 alignment 证据]
    H --> J[schema v5 单一结果库]
    I --> J
    G --> J
```

结构解析继续使用当前确定性规则：

- HTML `<table>` 和可恢复行按 `<tr>` 提取为 `table_row`；
- 带合法分隔行的 Markdown 管道表格按行提取为 `table_row`；
- 普通 Markdown 内容标为 `prose`；
- 页码、纯符号、非正文和无法确定行边界的表格只保留上下文，不参与任一分支。

融合运行解析时保留短 prose，使相邻短段可以先组成连续 stream；表格分支仍在送入 SimHash 前执行固定 8 字
门槛。local-reuse 最终继续使用自己的 `min_match_chars` 验证区间。不能用一个解析门槛提前同时裁掉两类输入。

遇到任何已识别表格 source block，正文 stream 立即结束；表格后的正文建立新 stream。chain 的 seed 间隔和
候选窗口扩展都只能在单个 stream 内发生，不能跳过表格连接两侧正文。融合发生在结果库，不发生在文本流。

## 4. 第三种算法身份与配置

新增固定算法 ID 和目录：

```text
algorithm_id = hybrid-table-prose
algorithm_version = hybrid-table-prose-v1
experiments/results/hybrid-table-prose/<run>/
```

`AlgorithmId` 和 `AlgorithmConfig` 增加第三个显式成员。`HybridTableProseConfig` 由两个已验证配置组成：

- `table`：`StructuredSimHashConfig`，首轮只暴露现有 `hamming_threshold`，其 8 字门槛和其他研究包络不变；
- `prose`：`LocalReuseConfig` 的现有数值参数，`stream_scope` 固定为 `prose`，调用方不能改成 `all`。

CLI 选择 `--algorithm hybrid-table-prose` 时，必须同时提供 Hamming 阈值和全部 local-reuse 数值参数，不接受
`--stream-scope`。manifest 按 `config.algorithm.table` 和 `config.algorithm.prose` 分开记录，不能把两套阈值
压成一个“融合阈值”。

现有两个算法的 CLI、版本、默认配置、父目录和 manifest 保持不变。benchmark 可以单独选择第三种算法，也可
使用同一 comparison ID 运行三种 sibling；缺少其中任一种不影响另外两种结果的合法性。

## 5. 为什么不能直接继续写 schema v4

v4 的 `match_items.canonical_string_id` 全局唯一。同一规范文本如果同时出现在表格行和正文区间，第一次插入会
决定 `item_kind`，第二次插入会因 kind 不一致失败。即使强行复用同一个 item，也会让它只能进入一个组，重新
产生本轮明确禁止的 table-prose 混合关系。

因此第三种算法使用 schema v5。v5 只改变必要的身份约束：

```sql
UNIQUE(item_kind, canonical_string_id)
```

字符串仍全局去重；相同文本可以分别形成一个 `structured_unit` 表格 item 和一个 `aligned_region` 正文 item。
其余 v4 的 documents、source blocks、occurrence spans、groups、edges、metrics 和 alignment ops 继续使用，
不增加任意 JSON 或算法专用隐藏表。

v5 增加以下共同不变量：

1. 一个 group 的所有 item 必须具有相同 `item_kind`；
2. `structured_unit` 在融合运行中只能有 `table_row` occurrence，全部来源属于已识别表格 block；
3. `aligned_region` occurrence 的全部 spans 必须来自 prose block；
4. evidence edge 两端 item kind 相同；
5. `simhash-v1` edge 只能连接 `structured_unit`，不能有 alignment ops；
6. `banded-local-edit-v1` edge 只能连接 `aligned_region`，必须有完整 alignment ops；
7. 每个 item 仍只能进入一个组，但表格 item 和同文本正文 item 是两个不同 item。

group ID 使用显式命名空间：`table-exact-*`、`table-similar-*`、`prose-exact-*` 和 `prose-similar-*`，避免两个
分支各自从 1 编号时发生主键冲突。整数 item、occurrence 和 edge ID 只是库内主键，跨运行比较继续使用文本
摘要、来源和证据语义，不能依赖编号相同。

历史 v1-v4 不迁移、不改写。查看器为 v5 增加明确读取支持，未知 v6 继续拒绝。现有 v4 reader 和历史 reader
不能因“查询看起来相同”被改成无版本动态猜测。

## 6. 分组、metric 和查看行为

两个分支分别完成 exact/similar 分组，不建立跨分支候选、边或组：

- 表格 exact：同一完整 canonical table row 跨至少两个文档；
- 表格 similar：代表与成员存在通过阈值的 `simhash_hamming` 直连边；
- 正文 exact：同一 local-reuse aligned region 跨至少两个文档；
- 正文 similar：代表与成员存在通过阈值的 `edit_ratio` 直连边。

结果页继续使用 exact/similar 作为关系类别，同时给每个组显示稳定来源标签“表格 SimHash”或“正文局部复用”。
similar 详情按 edge verifier 展示自己的 metric；exact 详情按 item kind 显示来源类型。页面不得：

- 把 Hamming 和 edit ratio 换算成共同百分比；
- 把两个分支的组数直接相加解释为质量；
- 把相邻的正文、表格、正文三组伪装成一条连续匹配；
- 在浏览器临时重新计算另一种相似度。

manifest 同时记录总计数和分支计数，例如 `table_exact_groups`、`prose_exact_groups`；总数必须等于两个分支之和。
子阶段耗时使用 `table_*` 和 `prose_*` 前缀，避免两个 `fingerprinting` 被覆盖。失败诊断继续只保存白名单匿名
计数，不保存文本、单条候选或输入路径。

## 7. 预算与失败语义

第三种算法是一项覆盖面融合，不是性能优化。它至少承担完整 `local-reuse=prose` 的时间和结果成本，再增加
表格 SimHash 结果。已知事实是：

- `001-2` 的正文分支单独需要 548.75 秒，超过默认 300 秒；
- `002-21` 的正文分支单独需要 961.36 秒，且 122,929,152 B 已超过默认 100 MiB 结果预算；
- 加入表格结果不会让这两个数字下降。

一个融合运行共享一套 `RunLimits`、deadline、内存、edge spool、结果体积和临时空间预算。任一分支或最终合库
失败，整个运行失败并删除文本数据库；不得发布“只有表格”或“只有正文”的残缺融合结果。失败后仍可独立查看
另行完成的两种基线，但不能把它冒充本次融合运行的部分成功。

真实实验先保留默认预算，记录可预期的失败位置。若只因已知墙钟或结果体积边界失败，本文批准后允许另起明确
前缀的研究补跑，仅设置 `--no-timeout --no-result-byte-limit --max-blocks 120000`；文档数、输入规模、seed、
candidate、edge spool、内存和磁盘边界继续保留。补跑只用于取得完整研究结果，不改变默认预算。

## 8. 实施边界和顺序

批准后按以下顺序实施：

1. `config.py`、`cli.py`、`research/benchmark.py`：新增第三种显式算法和组合配置；
2. `storage.py`：schema v5、按 `(item_kind, canonical)` 去重和新的共同不变量；
3. `pipeline.py`：解析一次，抽取可复用的 table-only SimHash 和 prose-only local-reuse 核心，使用分支 group ID；
4. `validation.py`：新增 hybrid validator，按 item kind 分派现有证据重算，并拒绝跨分支关系；
5. `viewer/catalog.py`、`viewer/queries.py`、`viewer/server.py`：第三算法目录、v5 reader 和分支安全字段；
6. `viewer-ui/`：组来源标签和同一运行内的两种 evidence 展示；
7. Python、前端和 benchmark 测试；
8. 合成验收通过后才运行真实数据，并据新鲜结果更新 README、explanation、guide 和 reference。

重构现有私有函数时，必须让 `structured-simhash` 和 `local-reuse` 的规范结果保持不变。不得为了少写代码让
现有算法改用 v5，也不得先完整运行 structured-simhash 再从数据库删除 prose；表格过滤必须在 item、fingerprint
和候选建立前生效。

## 9. 机器验收

1. CLI 三种算法均可独立运行，错误混用参数时明确失败；
2. 合成输入同时包含表格和正文时，融合库同时存在两种 group 和两种证据，且不存在跨 kind edge；
3. 同一 canonical 文本同时出现在表格和正文时，形成两个 item、两个来源正确的组，不冲突也不合并；
4. 表格前后的正文保持两个 stream，256 字符候选扩展不能跨表；
5. hybrid 表格 item/verified edge 集等于同配置 table-only SimHash oracle；
6. hybrid 正文分支的规范 item、occurrence、edge、metric 和 alignment ops 等于同配置 `local-reuse=prose`；
7. exact/similar 总数等于两个分支计数之和，group ID 无冲突；
8. common、SimHash 和 local validator 分别能拒绝错来源、跨分支边、错 metric 和缺失/多余 alignment ops；
9. 任一分支或结果预算失败时只留下安全 `failure.json`，不发布部分 SQLite；
10. v1-v4 历史结果继续只读打开，v5 融合结果能在同一运行内浏览表格分数证据和正文对齐证据；
11. 现有两种算法的冻结合成结果不变，006 的兼容样本继续通过；
12. Python 全量测试、前端测试、前端构建、协作文档镜像和 diff 检查通过；
13. Git 不包含客户文本、真实 manifest、SQLite、日志、路径或大型产物。

## 10. 真实实验

批准实现后，先对 `001-2`、`002-21`、`006-3` 使用与现有两条路线相同的固定算法参数，各串行运行一次默认
预算融合算法。报告必须分开列出 table/prose 的 exact、similar、item、occurrence、edge、候选工作量和耗时。

`006-3` 预期在默认预算内完成，用于检查融合结果是否等于两个独立分支的规范并集。`001-2`、`002-21` 不预写
成功结论；若按第 7 节触发已知预算，再进行一次显式研究补跑。所有完成数据库执行完整性、外键、空闲页和
来源类型检查。没有人工标注时只报告覆盖关系和工程成本，不把融合组数解释为 precision 或律师价值。

## 11. 待批准选择

项目负责人批准本文时，需要同时确认：

1. 新增独立 `hybrid-table-prose`，现有两个算法原样保留；
2. 第三种算法一次解析、按结构标签分流并写一个原子结果库，不做查看器虚拟拼接；
3. 表格固定使用当前完整行 SimHash，正文固定使用 `local-reuse=prose`，不产生跨类型关系；
4. 使用 schema v5 允许同一 canonical 文本分别作为表格和正文 item，历史结果不迁移；
5. 两种 metric 和分组各自保留，只增加来源标签，不计算共同相似度；
6. 任一分支失败则融合运行整体失败，不发布残缺结果；
7. 默认预算先跑；已知预算失败后可按第 7 节显式关闭墙钟和结果字节上限取得完整研究证据；
8. 本轮不顺带实现单元格级表格匹配、正文候选剪枝或 SaaS 产品接口。
