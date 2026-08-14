# 旧语义兼容基线怎样工作

> **更新触发点。** 修改旧 Markdown 分块、规范化、exact、SimHash、MIH、代表中心分组、结果库或预算执行
> 机制时，必须在同一变更中更新本文；具体参数和数据形状以代码与测试为准。

旧 compare 的主要工程问题不是某一个循环慢，而是把跨文件全叉积、每条通过边和多个重复 JSON 绑在一起。
当前研究基线保留旧字符 bigram SimHash 的最终判定语义，但把候选、证据和用户视图拆开，便于以后只改变
其中一层并知道变化来自哪里。

本文解释已经实现的研究机制，不是 GovDoc-SaaS 的产品契约。批准依据见
`../design/0004-legacy-compatible-baseline.md`；配置与边界以 `../../src/govdoc_compare/` 和测试为权威。

## 1. 数据流

```mermaid
flowchart LR
    A[只读 Markdown] --> B[旧口径分块和 source spans]
    B --> C[字符串池与 occurrences]
    C --> D[跨文件 exact groups]
    C --> E[排除 exact 与过短文本]
    E --> F[兼容 SimHash]
    F --> G[四分区 MIH 召回]
    G --> H[完整汉明距离验真]
    H --> I[临时 SQLite 边图]
    I --> J[代表中心 star partition]
    J --> K[规范结果 SQLite]
    K --> L[有界分页摘要]
    K --> M[单组完整详情]
    L --> N[本地只读结果查看器]
    M --> N
```

源 Markdown 只读，客户文本只进入被 Git 忽略的运行目录。输出路径在创建父目录前先完成真实路径和软链接
边界校验；成功结果原子发布到 `experiments/results/`，已经存在的目标不会被覆盖。候选完整边图位于
`experiments/tmp/`，成功、失败或可捕获的中断后都会清理。

## 2. 文本和位置

旧分块器按空行切块，逐行清理有限的 Markdown 标记，再用合成空格连接仍非空的行。展示文本不保留原始
换行，但 occurrence 保存每个贡献行在原始 Markdown 中的 Unicode code point 半开区间。合成的块间空格和
表格单元格间空格没有伪造来源位置，因此一个块可以对应多个不连续 span。

exact 使用对展示文本再次执行旧规范化得到的 canonical text。旧规范化当前是幂等的，测试通过生成 Unicode
字符串持续断言这一点。similar 使用同一 canonical text；短文本过滤只发生在 similar，exact 不受影响。

## 3. exact、候选和证据

相同 canonical text 若覆盖至少两个文档，就形成一条 exact group，并保留所有 occurrences。同一文本只在
一个文档内重复时不输出 exact group。

未进入 exact 的 canonical text 每份只计算一次 64-bit SimHash。token 是相邻 Unicode 字符 bigram，token
哈希和 bit 累加规则逐 bit 对照旧实现；运行内 LRU 只减少重复 MD5，不改变指纹。

MIH 把指纹分为四个 16-bit 分区。它只负责找“值得计算完整距离”的 canonical pair；候选可以误召回，只有
完整汉明距离通过阈值才成为证据边。批准阈值范围内的探测半径由鸽巢原理保证零漏召回，随机、边界、密集
近邻和真实冻结子集测试都与暴力 oracle 比较最终边集合。

## 4. 为什么临时保存完整边、永久只留代表边

分组前需要完整通过边图，否则无法稳定处理链和冲突；永久保存全部边又会重现 pair 爆炸。因此完整边先
批量写入临时 SQLite，分组完成后删除。

分组器先做确定性 maximal matching，再把未匹配顶点分配给最高优先级的相邻 matching 端点。每个 canonical
text 恰好进入一组，每个非代表成员都与代表存在直接通过边。规范结果只保存这些代表证据，不能据此声称
两个非代表成员彼此相似。

## 5. 结果库和视图

`result.sqlite3` 是单一事实源，分别保存文档、去重字符串、occurrences、source spans、exact groups、
fingerprints、similar groups 和最小证据边。pipeline 完成前先执行 SQLite 完整性、外键和自定义不变量检查；
检查会验证 span 边界与顺序、exact occurrence 完整性、代表成员关系、最小证据数量，并从指纹重新计算永久边距离。

分页清单只返回稳定 ID、计数、长度和有界预览，不重复携带全部文本与 occurrences。用户明确请求某一组时，
单组详情才从结果库读取完整文本、成员、位置和证据边。这解决了“后端先加载完整大 JSON 再分页”的旧问题。

本地结果查看器把这两个读取能力呈现为浏览器界面：先选择一个已完成实验，再按页查看 exact/similar 清单；
选中一组后才加载完整文本、代表证据和目标 block 前后的有限上下文。查看器的 `queries.py` 直接读取当前
schema v1，未知 schema 会被拒绝；当前只有一种结果格式，因此不预建 adapter。查看器只接受 GET，并用
SQLite `mode=ro` 打开结果库，不产生标注、缓存或新文本报告。

运行入口由 Python 后端把目录名整理为日期、匿名测试序号、版本和轮次，React 前端只消费结构化字段。启动时
若显式提供真实测试集根目录，后端会用 manifest 内部的文档摘要只读匹配 `uploads/*.md`，仅把 basename 与
匿名文档 ID 返回页面；前端不知道真实目录和摘要，未匹配时继续显示 `d0001`。该过程不修改结果或测试集。

## 6. 仍未解决的问题

该基线只证明旧 SimHash 语义可以更稳定地计算和表达，不证明旧阈值对律师有效。以下工作仍未完成：

- 真实文本关系的 precision/recall 标注；
- 模板噪声与复核价值的独立标注和排序；
- 结构化分块、OCR 和超长块的候选改进；
- GovDoc-SaaS 中的产品接口、权限、任务调度和保留策略。

因此“工程预算通过”和“客户效果可接受”必须继续分开陈述。
