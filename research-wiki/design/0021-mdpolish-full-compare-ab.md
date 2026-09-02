# 0021：mdpolish 清洗前后七用例两算法完整 A/B

## 状态

已批准（2026-08-30）。项目负责人明确选择只运行算法 1 `structured-simhash` 和算法 3
`hybrid-table-prose`，不重复运行独立 `local-reuse`。

`supersedes: 0020-integrate-mdpolish-govdoc-preprocessing`，只替代 0020 第 11.4 节“不再次做无墙钟长跑”的验收边界；
0020 的 profile、bundle、schema v6、来源映射和其他迁移决定继续有效。

## 1. 要回答的问题

`govdoc-v1` 已证明能复现 pilot 清洗，也能把同一 prepared bundle 交给三种算法，但目前只有 `006-3` 的一次
清洗后代表运行。项目负责人现在要求完整回答：对七个真实 case，清洗前后在相同当前代码和算法参数下，两种算法的
耗时、工作量和最终匹配结果分别怎样变化。

旧结果不能直接充当本轮 A 组。它们来自不同实现提交、不同日期，部分 local-reuse 使用 `stream_scope=all`，部分受
300 秒或结果字节预算中断；拿这些结果与当前 schema v6 结果比较会把代码、参数和清洗影响混在一起。因此本轮同时
新跑当前 `none` 和 `govdoc-v1`。

## 2. 实验矩阵

| 维度 | 取值 |
|---|---|
| case | `001-2`、`002-21`、`003-10`、`004-2`、`005-3`、`006-3`、`007-4` |
| profile A | `none`，直接读取只读原始 Markdown |
| profile B | `govdoc-v1`，复用现有七个不可变 bundle |
| 算法 | `structured-simhash`、`hybrid-table-prose` |
| 重复 | 每个组合一次，共 28 次算法运行 |

独立 `local-reuse` 不运行。hybrid 的正文分支就是同参数 `local-reuse=prose`，并保存相同类型的正文 item、证据和
alignment ops；单独再跑算法 2 会重复本轮最昂贵的正文计算。正文耗时、工作量和结果变化从 hybrid 的 `prose_*`
字段及 aligned item 中单独比较。

每个 case 先串行运行 A 组两算法，再串行运行 B 组两算法；case 按编号顺序执行。单进程、单线程，不并行，避免把共享
机器的内存与 I/O 竞争主动放大。每个 profile 内两种算法共享一个匿名 comparison ID；A/B 因输入身份不同，不作为
viewer sibling。

## 3. 固定参数与“无上限”的含义

两种算法使用当前 guide 的同一组参数：Hamming 阈值 10；hybrid 的正文分支使用 `stream_scope=prose`、`kgram=16`、
`window=8`、`min_match=48`、`gap=256`、`drift=64`、`band=96`、`max_edit_ratio=0.20`、单 key 理论 pair
上限 100,000、总 seed pair 上限 5,000,000、alignment candidate 上限 250,000。hybrid 正文分支使用相同参数。

本轮“无上限”精确定义为：

- 使用 `--no-timeout`，不设 300 秒墙钟；
- 使用 `--no-result-byte-limit`，不设动态/100 MiB 结果文件上限；
- 使用 `--max-blocks 120000`，覆盖已知 `002-21` 规模。

不关闭输入尺寸、单 block、文档数、edge spool、SimHash candidate/verified edge、seed pair、alignment candidate、
页面体积、内存和物理磁盘边界。它们用于阻止失控物化，不是环境变量限制；若其中任一触发，记录为实验失败并停止
扩大边界，不临时改参数重跑。

## 4. 公平计时

- 两组使用同一工作树、conda 环境、算法参数和机器，均由 benchmark 子进程内的 monotonic 墙钟计时；
- 算法 elapsed 包含读取算法输入、解析、匹配、分组、验证、压实和页面预算测量；
- B 组 benchmark 必须报告 bundle `reused`，不得再次执行 mdpolish；
- 首次 prepare 的既有 182.96 秒作为独立一次性成本报告，不并入每个算法 elapsed，也不重复分摊三次；
- 每个组合只有一次测量，因此时间比只叫“本机本轮观察值”，不叫稳定加速比。

机器不是独占环境。运行前记录 CPU、内存和磁盘状态，运行期间保留 tmux 日志；明显的外部资源争用只能作为解释，
不能通过挑选有利的历史时间替换本轮结果。

## 5. 结果怎样比较

### 5.1 工程与工作量

逐 case、逐算法并排比较：

- 总耗时、stage/component 耗时、峰值 RSS、结果字节；
- 输入字节/code point、source block、match block；
- SimHash candidate、verified edge；
- local-reuse stream 字符、fingerprint、seed pair、alignment candidate、DP 格子、accepted region；
- exact/similar group、永久证据边、match item 和 occurrence。

同时给出 A、B、绝对差和 `B/A`。A 为零时不计算比值。

### 5.2 规范匹配内容

只比较计数不够。本轮增加只读分析脚本，在内存中对完成数据库构造匿名语义签名：

- exact 签名：item kind、canonical 文本 SHA-256、参与文档集合；
- similar group 签名：item kind、代表文本摘要、有序成员文本摘要集合；
- evidence 签名：两端文本摘要、metric 名称/方向/值；local-reuse 另含规范 alignment ops 摘要；
- occurrence coverage 签名：item 文本摘要、document ID 和出现次数，不把 prepared offset 当原文 offset。

每类只输出 A/B 数量、交集、A-only、B-only 和 Jaccard；不输出单条文本、文本摘要、位置或文件名。这样能区分
“只是计数接近”和“实际匹配关系相同”，同时避免把客户内容指纹写入小型报告。

schema v4/v5 与 v6 的 preprocessing 表不参与算法结果集合比较；v6 先单独验证 bundle、profile 和 source map。
清洗改变文本边界时，local-reuse 的 item/对齐签名可能合法重排，本轮如实量化，不预设必须完全相等。

## 6. 输出与安全

- 原始输入始终只读；existing bundle、历史结果和 pilot 不覆盖、不删除；
- 大型结果、benchmark summary、A/B JSON 和日志只写被 Git 忽略的 `experiments/results/`、`experiments/tmp/`；
- tracked reference 只记录匿名聚合、参数、运行身份、成功/失败和解释，不包含客户文本、文件名、单条摘要或位置；
- 运行前确认输出前缀、tmux 会话和日志不存在；每个算法沿用原子发布，失败不留下部分数据库；
- 每个 case 开始前检查磁盘；可用空间低于 1 TiB 时停止后续调度，不删除既有数据自救。

## 7. 验收和停止条件

1. 28 个组合均被尝试；保留安全上限触发时明确记录，不把失败当空结果；
2. B 组七个 case 全部复用既有 bundle，两种算法不运行 mdpolish；
3. 完成结果通过 SQLite integrity、外键、schema、manifest/DB 和算法 validator 检查；
4. A/B 算法参数完全相同，仅 profile、输入身份和结果 schema 不同；
5. 输出逐 case 时间、资源、工作量、结果计数和规范内容集合差异；
6. 单次时间不概括为稳定性能，组数下降不概括为 precision 提升；
7. 新增分析脚本有合成测试，完整 Python/前端测试、构建、文档镜像和 diff 检查通过；
8. 新增日期化 reference，并更新根 README 当前事实；
9. 不修改真实输入、pilot、GovDoc-SaaS，不提交、不推送、不创建 PR。

## 8. 预计成本

历史同参数附近的 `001-2`、`002-21` 单次 hybrid 正文分支约需 10—17 分钟，其他 case 也有分钟级运行。
本轮 28 次完全串行，预计需要数小时，实际以 tmux 新鲜日志为准。已有 38 TiB 可用磁盘足以容纳历史量级结果，
但无结果字节上限仍不等于允许无限写盘。

## 9. 批准项

批准本文表示同时确认：

1. 新跑当前代码的 A/B，不拿旧日期结果充当公平基线；
2. 运行 28 个单轮组合，B 组复用已有 bundle；
3. 只关闭墙钟和结果体积上限，保留第 3 节列出的安全上限；
4. 使用匿名规范签名集合比较实际结果，而不只比较组数；
5. 接受数小时串行运行和 Git 忽略目录中的大型产出。
