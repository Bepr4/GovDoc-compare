# 0007：结构感知分块与低信息匹配过滤

## 状态

已批准。2026-08-14，项目负责人确认按本文实施结构感知候选算法，并要求在独立 feature 分支完成代码。
本文自此冻结，后续决策变化须新建设计并指向本文。

本文批准的两项核心规则是：

1. 规范化后长度小于 8 的内容不参与任何匹配；
2. 表格只用提取后的非空内容匹配，但查看结果时必须保留并展示原始 Markdown，明确标识它来自表格和经过
   内容提取。

本文把这两项要求与页码噪声处理写成可实施、可验证的候选设计。

本文不回写已经冻结的 `0004-legacy-compatible-baseline.md`。若获批准，`0004` 继续作为旧语义工程基线，
本文批准一个结构感知候选算法；候选完成验证后，仍需新建设计决定是否取代旧基线。

## 1. 从实际失败开始

旧语义基线已经解决全叉积和结果物化的工程问题，但人工浏览暴露了三类集中噪声：

1. HTML 表格的 `<table>`、`<tr>`、`<td>` 等重复标签进入 SimHash，空单元格较多的标准表格仅因骨架
   相似而形成大量近似组；
2. 独立成块的字段标签和极短文本只要跨文档相同，就直接进入 exact；
3. `第 N 页 共 M 页` 一类页码标签既可能因数字相同进入 exact，也可能因字符 bigram 相近进入 similar。

本轮只读统计没有打印或提交客户原文，结果如下：

| 现象 | 当前结果 |
|---|---:|
| `001-2` similar 组 | 1,154 |
| `001-2` 含 HTML 表格成员的 similar 组 | 1,084（93.9%） |
| `001-2` 永久表格到表格证据边 | 1,119 |
| 去掉 HTML 标签后距离超过 10 的上述证据边 | 1,054（94.2%） |
| 七个用例 exact 组 | 5,654 |
| 七个用例长度不超过 16 的 exact 组 | 2,636（46.6%） |
| `001-2` 页码标签 occurrence | 1,027 |
| `001-2` 页码 exact / similar 组 | 53 / 46 |

“去掉 HTML 标签后重算”只是根因诊断，不是候选算法的质量结论。它证明当前距离主要受标记支配，不能证明
整表去标签就是合适的匹配粒度。

## 2. 根因

当前 `legacy-markdown-v1` 按空行切块，只特殊处理 Markdown 管道表格。HTML 表格作为普通文本保留，随后
exact 和 similar 都使用同一 canonical text。字符 bigram SimHash 会重复计算大量相同标签 bigram，表格
内容在长标签串中的权重反而很低。

exact 的成立条件只有“规范化文本跨至少两个文档相同”，没有最短长度和结构角色过滤。similar 已经排除
长度小于 8 的 canonical text，但固定汉明阈值 10 不随文本长度变化；页码等长度达到 8 的短模板仍可能通过。

因此不能只调整一个全局 SimHash 阈值：

- 降低汉明阈值不能消除 exact 中的短文本和页码；
- 提高 similar 最短长度不会影响 exact，也不会消除长 HTML 表格；
- 添加零散停用短语只能覆盖已见样本，无法处理新模板；
- 把页码数字替换为占位符会让不同页码更容易聚成同一组。

## 3. 本轮目标与非目标

### 3.1 目标

1. HTML 与 Markdown 表格的结构标记不参与 exact 或 similar；
2. 表格按行提取非空单元格文本，空表格骨架不产生证据；
3. 规范化后长度小于 8 的内容统一不进入 exact 或 similar，长度恰好为 8 的内容保留；
4. 高置信页码和纯结构片段不进入 exact 或 similar；
5. 每条表格匹配同时保存提取内容与原始 Markdown 来源，查看器明确说明“这是表格内容提取后的匹配”；
6. 表格行仍能定位到原始 Markdown source spans，并继续满足代表中心证据约束；
7. 与旧基线在七个真实用例上做可复现的计数、性能和人工可复核性对照。

### 3.2 非目标

- 不要求项目负责人判断某句通用文本是否具有律师复核价值；
- 不在本轮建立双轴人工标注、precision/recall 或律师验收门槛；
- 不判断匹配是否构成串标或围标；
- 不恢复 Markdown 中已经丢失的 PDF 页码、版面坐标和表格样式；
- 不引入 embedding、外部模型、数据库服务或新的生产依赖；
- 不维护客户短语黑名单；
- 不修改、复制或标注到真实测试集目录，也不改写现有实验结果；
- 不在本设计中决定 GovDoc-SaaS 的接口、页面或默认规则。

没有律师标注时，本轮只能验证规则是否按定义执行、已知结构噪声是否消失以及工程预算是否满足，不能宣称
剩余结果都具有业务价值。

## 4. 决定

### 4.1 长度小于 8 统一排除

长度门槛作用于所有匹配类别：

```text
match_text = 结构提取并规范化后的文本

if len(match_text) < 8:
    不进入 exact
    不计算 fingerprint
    不进入 candidate / similar
```

“长度”沿用当前 Python 字符串口径，指规范化后 Unicode code point 数，包含规范化后保留的单个词间空格，
不按 UTF-8 字节或浏览器 UTF-16 code unit 计数。长度恰好为 8 时保留。

正文先执行现有 Markdown 清理和空白规范化，再计数。表格先按第 4.2 节去标签、解实体、删除空单元格并连接
内容，再计数。HTML 标签、属性和空单元格不允许帮助表格达到长度门槛。

被排除的短内容仍保留在原始 source block 中，可作为上下文查看；它只是不产生匹配 occurrence。manifest
分别记录 `short_prose_blocks` 和 `short_table_rows`，不记录文本。

### 4.2 表格按行提取非空内容

比较过以下方案：

| 方案 | 优点 | 主要问题 | 决定 |
|---|---|---|---|
| 继续匹配原始 HTML | 保持旧语义 | 标签主导距离，已被真实结果否定 | 仅保留为基线 |
| 整表去标签后匹配 | 改动小 | 整表仍过长，局部内容和大量空行混在一起 | 不实现 |
| 按行提取非空单元格后匹配 | 证据粒度可复核，空骨架不再主导 | 需要保存“原表格 → 提取行”的来源关系 | **采用** |
| 表格专用语义模型 | 可能理解列语义 | 引入模型和标注依赖 | 本轮不采用 |

一个原始表格是 source block；其中每个有可见内容的行是候选 match unit：

```text
原始 table Markdown
  → 原样保存为 source block
  → 解析 row / cell
  → 单元格文本去标签、解实体、规范化空白
  → 丢弃空单元格但保持剩余单元格顺序
  → 以单个空格连接为 row match text
  → 长度至少 8 时进入 exact / similar
```

HTML 标签、属性、空单元格数量和视觉边框不进入 match text。完全没有可见文本的表格不产生 match unit。
表头和只有序号的行不再设置额外主观规则；只执行同一个长度门槛，避免在没有律师判断能力时继续猜测价值。

首版使用 Python 标准库解析规则良好的 HTML，并覆盖多行 table、HTML entity、单元格内 Markdown 和嵌套
行内标签。解析失败必须计入具名诊断；禁止悄悄回退为原始 HTML SimHash。失败表格保留原始 Markdown，
但不产生 match unit。

Markdown 管道表格采用同一 row/cell 输出语义，避免 HTML 与管道表格出现两套相互矛盾的匹配规则。

### 4.3 页码和明确非内容块

首版识别完整块均符合的高置信页码格式，至少覆盖空白变化下的 `第 N 页 共 M 页`。规则必须锚定整个块，
不能因为正文中局部出现“第 N 页”就排除正文。

识别出的页码保留原始 Markdown 和位置用于上下文，但不产生 match unit。数字不得先替换为占位符再参与
匹配。

去除结构后为空、纯标点或表格中没有任何可见单元格内容的块采用同样处理。不增加通用声明、模板句等需要
业务判断的词表规则。

## 5. 原文、提取内容与结果 schema v2

### 5.1 为什么 v1 不够

v1 的一个 occurrence 同时承担“上下文块”和“匹配单元”两个角色。表格按行后，一个原始表格会产生多个
匹配行；如果把完整表格复制到每个 occurrence，会重复保存大量客户文本，如果只保存提取行，又无法在结果
中看到原始 Markdown。

因此 v2 只解决一个明确问题：把原始 source block 与从中派生的 match unit 分开。它不提前加入复核价值、
主次级排序或通用标注字段。

### 5.2 新增 `source_blocks`

结构识别器先把完整 HTML table 区域、连续 Markdown 管道表格和普通空行段落切成 source block；即使 HTML
table 内部出现空行，也不能把同一张表拆成多个 source block。每个识别后的原始块只保存一次：

```sql
CREATE TABLE source_blocks (
    source_block_id TEXT PRIMARY KEY,
    document_id TEXT NOT NULL REFERENCES documents(document_id),
    source_block_index INTEGER NOT NULL,
    block_kind TEXT NOT NULL,
    raw_markdown_string_id INTEGER NOT NULL REFERENCES strings(string_id),
    source_start INTEGER NOT NULL,
    source_end INTEGER NOT NULL,
    UNIQUE(document_id, source_block_index),
    CHECK(source_start < source_end),
    CHECK(block_kind IN (
        'prose', 'html_table', 'pipe_table', 'layout_noise',
        'non_content', 'table_parse_failed'
    ))
);
```

`block_kind` 首版只允许：

- `prose`：普通 Markdown 块；
- `html_table`：HTML 表格；
- `pipe_table`：Markdown 管道表格；
- `layout_noise`：识别出的页码；
- `non_content`：去除结构后为空或纯标点；
- `table_parse_failed`：检测为表格但无法可靠解析。

`raw_markdown_string_id` 指向未经 Markdown 清理的原始块内容。查看器只能将其作为转义后的纯文本展示，
不能把客户 HTML 直接插入 DOM 执行。

### 5.3 occurrence 改为派生匹配单元

v2 的 occurrence 只表示真正进入 exact/similar 的匹配单元，在 v1 字段基础上增加：

```sql
source_block_id TEXT NOT NULL REFERENCES source_blocks(source_block_id),
source_unit_index INTEGER NOT NULL,
unit_kind TEXT NOT NULL,
UNIQUE(source_block_id, source_unit_index)
```

- 普通正文通常一个 source block 对应一个 `prose` occurrence；
- 表格一个 source block 可以对应多个 `table_row` occurrences；
- 既有 `block_index` 继续表示文档内全部 match unit 的稳定顺序；`source_unit_index` 表示父 source block 内的
  顺序，普通正文为 0，表格行为 0-based 行序号；
- 页码、非内容、解析失败表格和长度小于 8 的内容只有 source block，没有 occurrence；
- `display_string_id` 保存提取后的可读文本；
- `canonical_string_id` 保存 exact 和 similar 共用的规范化 match text；
- `occurrence_spans` 保存该正文或表格行实际贡献内容的原始 source spans。

本轮不再增加独立 `similar_text`：exact 和 similar 使用同一份去结构后的 canonical text，避免无证据地
扩大模型。

documents、strings、fingerprints、exact groups、similar groups、evidence edges 和代表中心分组语义保持
不变。v2 只调整 occurrence 来源关系和相应完整性检查。

### 5.4 不迁移历史结果

- 新运行写 `PRAGMA user_version = 2`；
- 现有 v1 结果保持字节不变，不补字段、不迁移；
- 查看器根据 `user_version` 使用明确的 v1 或 v2 查询；
- 当前只需要两个具体读取版本，不建立通用 adapter/plugin 系统；
- 未知版本继续拒绝读取。

## 6. 查看器怎样展示

表格匹配详情必须同时展示：

```text
[表格 · 已提取第 3 行用于匹配]

用于匹配的内容
项目名称 金额 备注

原始 Markdown
<table>...</table>
```

具体要求：

1. 代表和成员都显示 `表格` 标记，并说明使用了哪一个提取行；
2. “用于匹配的内容”来自 occurrence 的 display/canonical text；
3. “原始 Markdown”来自父 `source_blocks.raw_markdown_string_id`，以保留空白的纯文本方式展示；
4. 原始 Markdown 默认折叠，用户明确展开后加载完整内容，避免一个长表格挤满页面；
5. source spans 标明当前提取行来自原表格的哪些区间；首版不承诺在 HTML 里做逐字符彩色高亮；
6. occurrence 上下文按 source block 顺序展示，因此短内容和页码虽然不匹配，仍能作为原文上下文出现；
7. v1 历史结果维持现有显示，不伪造表格类型或原始 Markdown。

## 7. 验证与对照

### 7.1 本轮不做业务价值标注

项目负责人不是律师，无法可靠判断通用声明或模板内容是否值得业务复核。本轮不要求双轴人工标注，也不以
人工 precision/recall 作为完成门槛。

只验证以下可客观复核的事实：

- 长度小于 8 的规范化内容没有进入任何匹配类别；
- 表格 match text 不含 HTML/Markdown 结构标记和空单元格；
- 页码没有进入匹配；
- 每个表格 occurrence 能回到唯一原始表格和有效 source spans；
- 查看器展示的原始 Markdown 与本次只读输入对应区间逐字符一致；
- 结果计数、性能、容量和数据库不变量满足预算。

人工浏览只用于确认“表格识别标记、提取内容、原始 Markdown 和位置关系”是否展示正确，不把这种浏览解释
成律师质量验收。

### 7.2 对照运行

同一输入只运行两个必要版本：

| 版本 | 作用 |
|---|---|
| `legacy` | `0004` 原始 HTML、exact 无长度门槛、similar 最短长度 8 的基线 |
| `structured-v1` | 表格按行提取、所有匹配最短长度 8、页码排除的候选 |

对照报告只陈述：

- source block、match unit、短内容排除、页码排除和表格解析失败计数；
- exact/similar 组、候选、通过边和永久边变化；
- 时间、峰值 RSS、临时 spool 和结果字节数；
- `001-2` 中仍含原始 HTML 标签的 match text 数，目标为 0。

组数下降不能单独解释为质量改善；没有律师标注时不得报告“业务 precision 提升”。

## 8. 实施范围与顺序

批准后按以下顺序实施，不修改外部仓库和真实测试集：

1. `src/govdoc_compare/models.py`、`config.py`：增加 source block、match unit 和结构解析版本；
2. 新建 `src/govdoc_compare/structured_text.py`：实现 HTML/Markdown 表格、页码和非内容识别；
3. `pipeline.py`、`storage.py`：统一长度门槛，写入 schema v2 并更新结果不变量；
4. 新建 `tests/test_structured_text.py`，更新 exact、pipeline 和 storage 合成测试；
5. `viewer/queries.py`、`server.py` 与 `viewer-ui/`：只读支持 v2 的表格来源展示，同时保留 v1；
6. `research/benchmark.py`：增加显式候选版本并生成可追溯对照；
7. 在七个真实用例上运行新鲜 benchmark 和查看器 smoke；
8. 根据客观结果更新 README、explanation、guide 和不含原文的小型汇总，不宣称律师质量已验收。

不创建人工标注系统、通用 parser 插件系统或新的运行时依赖，不修改 `GovDoc-SaaS` 或旧 compare 实现。

## 9. 验收条件

### 9.1 结构与匹配规则

- 合成长度 0–7 的正文和表格行产生 0 个 exact/similar 组，长度 8 的边界样本保留；
- HTML 与 Markdown 表格 match text 不含标签、属性、分隔行和空单元格；
- 空表格、空行、纯标点和纯页码产生 0 条 exact/similar 证据；
- 表格行内容顺序稳定，source spans 有序、不重叠且落在父 source block 范围内；
- 表格解析失败有明确安全计数，且不会回退到原始 HTML 匹配；
- v2 结果通过 SQLite 完整性、外键和现有代表证据不变量检查。

### 9.2 原文展示

- 每个表格 match unit 只引用一个父 source block，原始表格在结果库中只保存一次；
- API 明确返回 `block_kind`、提取行、原始 Markdown 和 source spans，不返回真实路径；
- 前端将原始 Markdown 作为文本转义，不执行其中的 HTML、脚本或链接；
- 表格详情明确显示“表格”和“已提取内容用于匹配”，不让提取文本冒充原文；
- 真实 smoke 中抽查的原始 Markdown 与只读输入对应 source 区间逐字符一致；
- v1 历史结果仍能只读打开，历史结果库 SHA-256 不变。

### 9.3 工程回归

- 七个真实用例均完整运行，不静默截断规范结果；
- 继续满足 `0003` 的 300 秒、4 GiB、结果体积和分页预算；
- 单独报告结构解析、表格分块、fingerprint 和候选阶段耗时；
- `001-2` 报告 source table、table row、被排除短行、解析失败、候选、通过边和组数变化；
- 所有真实输入保持只读，产物只进入仓库内被 Git 忽略的批准目录；
- 未经律师或获批标注实验验证，不宣称客户效果已完成。

## 10. 已知代价与待批准选择

- 表格按行会增加 occurrence 数，但预期缩短单个文本并减少标签导致的候选密集桶；实际成本必须实测；
- 统一删除长度小于 8 的 exact 会损失一部分真实相同短文本，这是项目负责人明确接受的本轮取舍；
- 行级证据可能丢失需要跨多行理解的整表关系，本轮先接受该边界，不增加未经验证的整表相似结果；
- 保存一份原始 source block 会增加结果字节数，但避免每个表格行重复保存整张表，仍须重新验证动态结果预算；
- schema v2 增加查看器两个明确读取分支，但使“原文”和“提取内容”的关系可复现；
- 本设计批准的是研究候选，不自动成为 GovDoc-SaaS 的产品算法。

项目负责人已经批准以下整组选择：

1. 规范化后长度小于 8 的内容统一排除 exact 和 similar，长度 8 保留；
2. 表格按行提取非空单元格内容，不实现整表去标签匹配；
3. 页码和明确非内容块保留为上下文，但不参与匹配；
4. schema v2 分开保存原始 source block 与派生 match unit，不加入复核价值字段；
5. 查看器同时显示“表格/提取内容”标记、用于匹配的文本和原始 Markdown；
6. 本轮不做律师价值标注，只做规则、来源映射、工程预算和人工展示正确性验证。
