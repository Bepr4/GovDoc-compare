# 结构感知匹配怎样工作

> **更新触发点。** 修改结构分块、统一长度门槛、页码识别、表格提取、exact、SimHash、结果 schema 或预算
> 执行机制时，必须在同一变更中更新本文；具体参数和数据形状以代码与测试为权威。

旧基线把 HTML 表格当普通文本，重复标签会主导 SimHash；独立短句会直接进入 exact，页码也可能进入两类
匹配。当前研究候选在进入 exact 和 similar 之前先区分原始 source block 与实际 match unit，解决这三类
已观察到的结构噪声。

本文描述已经实现的研究机制，不是 GovDoc-SaaS 的产品契约。批准依据见 `../design/0007-structure-aware-matching.md`、
`../design/0008-result-budget-seven-times.md` 和 `../design/0009-partial-html-table-recovery.md`。

## 1. 数据流

```mermaid
flowchart LR
    A[只读 Markdown] --> B[结构识别]
    B --> C[原始 source blocks]
    B --> D[正文或表格行 match units]
    D --> E[统一 8 字门槛]
    E --> F[跨文档 exact]
    E --> G[兼容 SimHash 与 MIH]
    G --> H[完整汉明距离验真]
    H --> I[代表中心分组]
    C --> J[schema v3 SQLite]
    F --> J
    I --> J
    J --> K[v1/v2/v3 只读查看器]
```

输入始终只读。敏感结果只写入被 Git 忽略的 `experiments/`；成功结果原子发布，失败结果清除数据库和临时
证据，只留下不含原文的 `failure.json`。

## 2. source block 和 match unit

普通 Markdown 仍按空行形成 source block。完整 HTML `<table>...</table>` 即使内部有空行也形成一个块；
Markdown 管道表格按连续表格区域识别。真实转换结果可能缺失闭合标签，因此下一个 `<tr>`、`td/th`、
`</table>`、相邻 `<table>` 或文档结尾可以结束已经有显式起点但没有闭合标签的当前结构。这个恢复只确定边界，
不把补出的标签送入匹配，也不跨入下一行或下一张表。

普通正文一个 source block 最多产生一个 prose match unit。表格逐行读取显式 `td/th` 单元格，去除标签、属性
和空单元格，解码 HTML entity，按原顺序用单个空格连接可见内容；每个达到门槛的行产生一个 table-row
match unit。纯空白行直接跳过。缺失闭合标签但边界可确定的表格记为 `html_table_recovered`；没有显式行或
单元格起点、无法确定内容归属的部分才不匹配。任何失败都不回退为原始 HTML SimHash。

每个表格行保存父 source block、0-based 原始行序号和覆盖整行的原文 span。完整原始表格只保存一次，查看器
可以同时显示提取后的匹配文本和转义后的原始 Markdown。

## 3. 统一过滤规则

正文完成既有 Markdown 清理和空白规范化，表格完成行级提取后，统一按 Python Unicode code point 计数：

```text
长度 < 8  → 不进入 exact，也不计算 fingerprint
长度 = 8  → 保留
```

完整块匹配 `第 N 页 共 M 页` 的高置信页码，以及纯标点或清理后为空的块，也不产生 occurrence。它们仍作为
source block 出现在上下文中。规则锚定完整块，不会因为正文局部引用页码而删除整段正文。

## 4. exact、similar 和证据

跨至少两个文档具有相同 canonical text 的 match unit 形成 exact group。其余文本每个 canonical 只计算一次
旧兼容 64-bit 字符 bigram SimHash；四分区 MIH 召回候选，再以完整汉明距离验真。

完整通过边临时写入 SQLite。分组继续使用确定性代表中心 star partition，永久结果只保留每个非代表成员到
代表的直接证据。结构候选没有改变 SimHash、MIH、阈值或分组定义，变化只来自进入匹配前的文本粒度和过滤。

## 5. schema v3 与查看器

schema v2 已新增 `source_blocks`，occurrence 保存父 source block、source unit 序号和 `prose/table_row` 类型。
schema v3 保持这些关系，只增加 `html_table_recovered` source block 类型，并把 strings SHA-256 从 64 字符
十六进制压缩为等价的 32 字节 BLOB。历史结果不迁移。

查看器显式支持 v1、v2 和 v3。普通表格 occurrence 显示“表格 · 已提取第 N 行用于匹配”，恢复表格显示
“表格 · 修复后提取”；上方文本是参与匹配的提取内容，上下文是原始 Markdown 纯文本。React 不把客户 HTML
插入 DOM 执行。未知 schema 仍拒绝。

## 6. 工程边界

动态结果预算是 `max(5 MiB, 7 × 输入 Markdown 字节数)`，同时受 100 MiB 绝对上限约束。SQLite 使用紧凑的
结果内局部 ID、每表格行一个 span 和不改变逻辑 schema 的 `WITHOUT ROWID` 关系表控制来源映射开销。

七个真实用例各一次均在 300 秒、4 GiB、结果和分页预算内完成。单轮运行只能证明当前数据上的规则与工程
包络，不构成稳定性能分布，更不证明剩余匹配具有律师复核价值。当前未做业务 precision/recall 标注，也未
决定 GovDoc-SaaS 的接口、权限、任务调度或默认算法。局部恢复的实测数据见
`../reference/partial-html-table-recovery-benchmark-2026-08-14.md`。
