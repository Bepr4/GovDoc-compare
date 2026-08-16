# 0010：局部文本复用候选与多算法结果契约

## 状态

已批准。2026-08-16，项目负责人确认按本文实现两套算法、两级实验目录、schema v4、历史结果兼容和
查看器切换；本文自此冻结，后续决策变化须新建设计并用 `supersedes` 指向本文。

本文提出在保留现有结构感知 SimHash 候选的同时，增加一条独立的局部文本复用候选路线，并让两套算法能够
对同一匿名输入分别运行、分别保存、在同一个只读查看器中切换。本文不决定哪套算法成为 GovDoc-SaaS 的
产品方案，也不在没有业务标注时宣称局部复用优于 SimHash。

批准后，本文仅取代以下旧决定中与多算法运行冲突的部分：

- `0004` 中“只有一个固定 SimHash pipeline、所有新结果使用其专用物理 schema”的决定；
- `0005` 中“不为其他结果类型建立读取适配”和“详情固定解释为 SimHash Hamming”的决定；
- `0006` 中运行选择没有显式算法维度的决定。

本文不改变 `0007`、`0009` 已批准的结构识别、统一 8 字门槛、表格行提取、页码排除和当前 SimHash
判定语义。历史结果保持字节不变。若本文获批，现有算法成为可选择的 `structured-simhash` 研究路线，而不是
被局部复用算法覆盖。

## 1. 从当前代码的兼容性缺口开始

当前结果目录允许多个运行并存，但一次运行从入口到界面都绑定了 SimHash：

1. CLI 没有算法参数，只能构造含 `hamming_threshold` 的 `CompareConfig` 并调用固定 `run_compare`；
2. pipeline 固定执行 `exact → SimHash → MIH → Hamming 验真 → star grouping`；
3. schema v3 固定保存 8-byte `simhash64`，证据 metric 必须为 `simhash_hamming`，两端必须是完整
   canonical match unit；
4. schema 校验会重新计算 Hamming distance，并要求每个 similar 成员属于唯一代表中心组；
5. 查看器只接受 schema v1–v3，API 和 TypeScript 类型固定为 `exact/similar` 段落组；
6. 页面直接显示“SimHash Hamming”，上下文按单个 `block_index` 查询，不能表达跨 source block 的局部区间。

局部文本复用候选的证据两端是各自文档中的可变长度区间。区间可能跨 OCR 硬换行或多个 prose source block，
并且需要保存对齐后的相同、替换、插入和删除关系。把这种结果伪装成 v3 的完整段落和 Hamming distance 会
丢失证据，也会违反现有数据库不变量。

## 2. 研究问题、目标与非目标

### 2.1 研究问题

本文同时回答两个相互依赖的问题：

1. 不以空行段落为匹配边界时，局部指纹和位置对齐能否发现跨文档的连续文本复用区间；
2. 如何让该候选与 `structured-simhash` 共用运行、安全、分页和查看基础设施，同时保留各自真实证据语义。

局部复用候选验证的是“哪些字符区间存在可复核的文字复用关系”，不是“是否串标”。它与 SimHash 的输出
单位不同，结果组数、候选数和分数不能直接横向相减后解释为质量提升。

### 2.2 目标

1. CLI 和 Python 入口显式选择 `structured-simhash` 或 `local-reuse`；
2. 同一匿名输入的两套运行分别产生不可覆盖的结果目录，并通过匿名 comparison ID 关联；
3. 新结果使用一个能够表达完整 match unit 和跨块局部区间的 schema v4；
4. `structured-simhash` 写入 v4 时保持现有 exact、SimHash、MIH、阈值和代表中心语义；
5. `local-reuse` 使用局部指纹召回、位置链和有界局部对齐产生直接证据；
6. 查看器继续只读打开历史 v1–v3，并能按算法筛选和切换 v4 运行；
7. 页面根据证据类型显示真实 metric；局部复用对齐必须展示两端区间和差异，不能冒充 Hamming；
8. 两条路线继续满足客户数据只读、敏感产物隔离、原子发布和显式预算失败。

### 2.3 非目标

- 不在一个运行中同时执行两套算法或合并二者分数；
- 不由前端发起 compare、修改参数或现场重跑；
- 不引入 embedding、LLM、向量数据库、模型服务或新的生产依赖；
- 不在本轮建立律师标注系统、业务阈值或最终默认算法；
- 不把局部相似解释为串标、围标、抄袭或风险等级；
- 不迁移、补写或删除历史 v1–v3 结果；
- 不确定 GovDoc-SaaS 的 API、数据表、任务模型、页面或迁移方案；
- 不修改外部旧实现、真实测试集或 GovDoc-SaaS。

## 3. 方案比较与决定

### 3.1 两套算法怎样进入代码

| 方案 | 优点 | 主要问题 | 决定 |
|---|---|---|---|
| 复制一套完整 CLI/pipeline | 相互隔离 | 安全校验、发布和预算逻辑复制后容易漂移 | 否决 |
| 动态插件发现和注册 | 以后扩展方便 | 当前只有两个真实算法，提前引入加载和权限边界 | 否决 |
| 公共运行外壳加两个显式分支 | 共用边界层，算法语义仍独立 | 需要重构当前单体 pipeline | **采用** |

公共运行外壳只承担输入校验、只读读取、结果路径、临时目录、deadline、资源统计、原子发布和失败清理。
算法分派使用显式枚举和 `match`，不扫描模块、不加载第三方入口点：

```text
structured-simhash → 现有结构分块、exact、SimHash、MIH、star grouping
local-reuse       → 连续文本流、Winnowing、seed chaining、局部对齐、star grouping
```

两套配置使用 tagged dataclass，不把所有参数塞进一个允许无效组合的 `CompareConfig`。公共预算单独保存，
算法配置只包含本算法使用的参数。

### 3.2 两套结果怎样保存

| 方案 | 优点 | 主要问题 | 决定 |
|---|---|---|---|
| 两套算法写进同一个结果库 | 页面切换看似直接 | 运行耗时、失败状态和算法配置无法独立复现；一套失败会污染另一套 | 否决 |
| 局部区间伪装成 v3 occurrence | 改动最小 | 伪造段落、metric 和来源关系，无法跨块 | 否决 |
| 每套算法建立完全不同的永久 schema | 各自自由 | 查询、分页和前端长期重复实现 | 不采用 |
| 按算法分目录、每次运行独立结果，新运行共用 schema v4 | 算法边界直观，可复现、可比较 | 查看器需要兼容旧平铺目录和新两级目录 | **采用** |

一次运行只含一个算法。新结果先按算法 ID 建立固定目录，各次运行再作为该目录的直接子目录：

```text
experiments/results/
├── structured-simhash/
│   └── <series>-v<version>-<timestamp>-<case>-r<repeat>/
└── local-reuse/
    └── <series>-v<version>-<timestamp>-<case>-r<repeat>/
```

首轮算法目录只允许精确的 `structured-simhash` 和 `local-reuse`，不得由 manifest 或用户输入任意扩展。
父目录和运行目录都不能是软链接；新写入目标必须正好位于上述两级结构，不能继续把新结果写到 results 根目录，
也不能增加更深的任意路径。manifest 的 algorithm ID 必须与父目录一致，否则该运行无效。

历史平铺在 `experiments/results/<legacy-run>/` 的 v1–v3 结果不移动、不改名，查看器保留只读扫描；新 pipeline
只写两级目录。这样不会通过一次目录整理改写或遗失已有敏感实验产物。

相同输入下两个算法运行的 manifest 使用同一个由调用方或 benchmark 生成的匿名 `comparison_id`。它只能匹配
`[A-Za-z0-9][A-Za-z0-9._-]{0,63}`，不得包含客户名、文件名或路径。查看器只把相同 `comparison_id` 的
完成运行作为可切换对照；它不靠运行时间或文件名猜测输入相同。

### 3.3 新旧结果怎样由查看器读取

| 方案 | 优点 | 主要问题 | 决定 |
|---|---|---|---|
| 把 v1–v3 迁移到 v4 | 查询统一 | 会改写敏感历史产物，违反冻结和只读边界 | 否决 |
| 在 React 中直接判断每个 SQLite 版本 | 后端少代码 | 前端接触物理 schema，类型和安全边界混乱 | 否决 |
| 后端两个明确 reader，输出共同 API | 历史不动，前端只认逻辑结果 | 后端保留有限兼容分支 | **采用** |

后端只建立两个已知读取族：`LegacyResultReader` 读取 v1–v3，`V4ResultReader` 读取 v4。二者由一个薄 facade
输出共同 API；不建立动态 schema 插件系统。未知 v5 及以后仍拒绝读取，除非新设计批准。

历史 manifest 若包含现有 `simhash`/`mih` 字段，查看器将其安全标识为 `structured-simhash`；历史运行没有
`comparison_id`，仍可单独查看，但不提供“一键切换到另一算法”。

## 4. 运行与 manifest 契约

### 4.1 入口

目标 CLI：

```bash
conda run -n GovDoc-SaaS python -m govdoc_compare run \
  --algorithm structured-simhash \
  --comparison-id study-20260816-001 \
  --case-id 001-2 \
  --input d0001=/read-only/a.md \
  --input d0002=/read-only/b.md \
  --output experiments/results/structured-simhash/full-v1-...
```

`--algorithm` 和 `--comparison-id` 对新运行均为必填。这样现有命令不会在重构后悄悄使用某个默认算法。
benchmark 必须选择固定算法父目录，并把同一 algorithm ID 写进 manifest；`--output-prefix` 只命名父目录下的
具体运行，不能决定算法。

Python 入口使用显式联合类型：

```python
AlgorithmConfig = StructuredSimHashConfig | LocalReuseConfig

def run_compare(
    documents: Sequence[InputDocument],
    output_dir: Path,
    *,
    case_id: str,
    comparison_id: str,
    limits: RunLimits,
    algorithm: AlgorithmConfig,
) -> RunSummary:
    ...
```

公共 `RunLimits` 保留文档数、输入字节/code point、source block、候选、临时文件、结果、内存和时间预算。
`StructuredSimHashConfig` 保留当前已批准的 Hamming 阈值、最短 8 字和 token hash cache。
`LocalReuseConfig` 的参数见第 6.4 节，首轮不设置隐式产品默认值，实验命令必须全部显式给出。

### 4.2 manifest v2

新运行写 manifest schema v2；SQLite 物理版本仍由 `PRAGMA user_version = 4` 独立表示。manifest 至少新增或
重组为：

```json
{
  "schema_version": 2,
  "case_id": "001-2",
  "comparison_id": "study-20260816-001",
  "algorithm": {
    "id": "local-reuse",
    "version": "winnowing-align-v1",
    "components": {
      "text_stream": "structured-continuous-v1",
      "fingerprint": "robust-winnowing-v1",
      "verifier": "banded-local-alignment-v1",
      "grouping": "maximal-matching-star-v2"
    }
  },
  "config": {
    "limits": {},
    "algorithm": {}
  }
}
```

文档摘要、环境、Git、阶段时间、匿名计数和安全字节统计继续保留。安全 overview 只返回白名单字段，新增的
algorithm ID/version、comparison ID 和数值配置必须分别校验；不得把任意 manifest 字符串原样透传给浏览器。

公共阶段统一为：

```text
created → ingesting → matching → grouping → validating → completed
```

算法可以在 manifest 的 `component_seconds` 中记录白名单子阶段。SimHash 使用 `exact_matching`、
`fingerprinting`、`candidate_search`，局部复用使用 `stream_building`、`fingerprinting`、`seed_chaining`、
`alignment`。公共状态机不再因为算法不同而伪造无意义阶段。

## 5. schema v4：算法无关的证据核心

### 5.1 保留对象

v4 继续使用单个 `result.sqlite3`，保留以下已验证边界：

- `documents`：匿名文档 ID、顺序、摘要和规模；
- `strings`：展示、规范化和原始 Markdown 字符串单份存储；
- `source_blocks`：原始 Markdown 上下文和结构类型；
- SQLite 外键、显式稳定排序、分页、原子发布和只读查看。

算法 fingerprint、Winnowing posting 和完整候选图只属于临时计算，不作为规范结果永久保存。规范结果保存
重算证据所需的文本、来源、算法版本、主要 metric 和局部对齐操作。

### 5.2 item、occurrence 和跨块来源

v3 的 occurrence 同时隐含“一个完整 match unit”。v4 改为：

```text
match item：参与分组和证据边的去重文本对象
occurrence：该 item 在某个文档中的一次出现
source spans：该 occurrence 对原始 Markdown 的有序来源区间
```

核心关系：

```sql
CREATE TABLE match_items (
    item_id INTEGER PRIMARY KEY,
    item_kind TEXT NOT NULL,
    display_string_id INTEGER NOT NULL REFERENCES strings(string_id),
    canonical_string_id INTEGER NOT NULL REFERENCES strings(string_id)
);

CREATE TABLE occurrences (
    occurrence_id INTEGER PRIMARY KEY,
    item_id INTEGER NOT NULL REFERENCES match_items(item_id),
    document_id TEXT NOT NULL REFERENCES documents(document_id),
    occurrence_index INTEGER NOT NULL,
    UNIQUE(item_id, document_id, occurrence_index)
);

CREATE TABLE occurrence_spans (
    occurrence_id INTEGER NOT NULL REFERENCES occurrences(occurrence_id),
    ordinal INTEGER NOT NULL,
    source_start INTEGER NOT NULL,
    source_end INTEGER NOT NULL,
    PRIMARY KEY(occurrence_id, ordinal),
    CHECK(source_start < source_end)
);
```

`item_kind` 首轮只有 `structured_unit` 和 `aligned_region`。`structured_unit` 映射当前 prose/table-row
match unit；`aligned_region` 表示局部复用验证后得到的可变区间。

v4 occurrence 不再强制只属于一个 source block。其 spans 必须位于同一 `document_id`，有序、不重叠且落在
原始 Markdown 长度内；查看器通过 span 与 source block 的相交关系加载上下文。这样局部区间可以跨 OCR
硬换行和相邻 prose block，SimHash 的单块 occurrence 仍是它的严格子集。

### 5.3 group、edge 和 metric

v4 使用共同组模型：

```sql
CREATE TABLE match_groups (
    group_id TEXT PRIMARY KEY,
    category TEXT NOT NULL CHECK(category IN ('exact', 'similar')),
    representative_item_id INTEGER REFERENCES match_items(item_id)
);

CREATE TABLE group_members (
    group_id TEXT NOT NULL REFERENCES match_groups(group_id),
    item_id INTEGER NOT NULL REFERENCES match_items(item_id),
    PRIMARY KEY(group_id, item_id),
    UNIQUE(item_id)
);

CREATE TABLE evidence_edges (
    edge_id INTEGER PRIMARY KEY,
    left_item_id INTEGER NOT NULL REFERENCES match_items(item_id),
    right_item_id INTEGER NOT NULL REFERENCES match_items(item_id),
    verifier TEXT NOT NULL,
    primary_metric TEXT NOT NULL,
    primary_value REAL NOT NULL,
    threshold REAL NOT NULL,
    score_direction TEXT NOT NULL CHECK(score_direction IN ('lower', 'higher')),
    CHECK(left_item_id < right_item_id),
    UNIQUE(left_item_id, right_item_id)
);

CREATE TABLE edge_metrics (
    edge_id INTEGER NOT NULL REFERENCES evidence_edges(edge_id),
    name TEXT NOT NULL,
    value REAL NOT NULL,
    PRIMARY KEY(edge_id, name)
);

CREATE TABLE group_evidence (
    group_id TEXT NOT NULL REFERENCES match_groups(group_id),
    edge_id INTEGER NOT NULL REFERENCES evidence_edges(edge_id),
    PRIMARY KEY(group_id, edge_id)
);
```

共同不变量：

- exact group 只有一个 canonical item，该 item 的 occurrences 覆盖至少两个文档，代表可以为空；
- similar group 至少两个 item，代表必须是成员，每个非代表成员都有一条代表直连证据；
- 每个永久 item 只进入一个组；局部算法若产生重叠但文本或边界不同的 item，可以形成不同组，必须统计组间
  span 重叠，不能假装它们互斥；
- 证据边至少存在一对来自不同文档的左右 occurrence；
- `primary_value` 是否通过阈值由 `score_direction` 决定，不能继续假设越小越相似；
- SimHash edge 使用 `simhash_hamming`、整数值和 `lower`；局部复用使用显式对齐 metric，不转换成含义不明的
  “相似度百分比”。

具体算法不变量不塞进通用 SQLite 校验。`ResultStorage.validate_common()` 检查结构、来源、组和边；pipeline
再显式调用 `validate_structured_simhash()` 或 `validate_local_reuse()` 重算算法证据。storage 不反向导入算法。

### 5.4 局部对齐操作

局部复用的 diff 是规范证据的一部分，不由浏览器临时猜测。v4 增加：

```sql
CREATE TABLE alignment_ops (
    edge_id INTEGER NOT NULL REFERENCES evidence_edges(edge_id),
    ordinal INTEGER NOT NULL,
    operation TEXT NOT NULL CHECK(operation IN ('equal', 'replace', 'insert', 'delete')),
    left_start INTEGER NOT NULL,
    left_end INTEGER NOT NULL,
    right_start INTEGER NOT NULL,
    right_end INTEGER NOT NULL,
    PRIMARY KEY(edge_id, ordinal)
);
```

这些 offset 指向两端 item 的规范化展示字符串，按 Python Unicode code point 计数。`insert/delete` 允许一侧
为空区间；其他操作两侧都必须非空。操作必须首尾连续覆盖两端用于判定的完整字符串，按 verifier 的确定性
tie-break 生成。SimHash edge 不写 alignment op。

## 6. `local-reuse` 候选算法

### 6.1 为什么选择 Winnowing + seed-and-extend

比较的独立路线：

| 路线 | 能发现什么 | 主要缺口 | 决定 |
|---|---|---|---|
| MinHash/LSH | shingle 集合整体重合 | 局部短区间嵌入长文时被稀释，位置证据需二次恢复 | 保留为后续块级基线 |
| 字符 n-gram BM25 | 罕见措辞重合 | 任务只有两文档时 IDF 不稳定，仍需局部验真 | 后续候选召回对照 |
| embedding/ANN | 深度改写和语义关系 | 模型依赖、误报和证据解释尚无标注支撑 | 本轮不采用 |
| Winnowing + 局部对齐 | 连续复制、局部增删改，天然带位置 | 深度改写召回有限；需要控制模板 posting | **采用** |

Winnowing 对字符 `k`-gram 计算局部指纹，并从每个连续 `w` 个 hash 的窗口中确定性选取一个代表。对规范化
字符流，长度至少 `t = k + w - 1` 的完全相同连续片段保证至少共享一个被选指纹。该保证只覆盖完全相同
子串和“指纹层至少相交”，不等于最终一定发射 seed pair。第 6.3 节的高频规则会进一步要求至少存在一个
可区分的发起锚点；带 OCR 错字、改写或完全由高频套话组成的区间召回必须实测，不得外推。

研究依据：[Winnowing: Local Algorithms for Document Fingerprinting](https://www.cs.princeton.edu/courses/archive/spring05/cos598E/bib/p76-schleimer.pdf)。

### 6.2 连续文本流与来源映射

本路线复用已验证的 Markdown/表格结构识别，但不把 prose source block 当作最终匹配单位：

1. 同一文档中相邻的可匹配 prose 内容按原始顺序连接为连续 prose stream；
2. OCR 硬换行和普通空行只规范化为单个空格，不形成硬匹配边界；
3. 每个表格行形成独立 stream，不跨行或跨表连接；
4. `layout_noise`、`non_content` 和 `table_parse_failed` 不进入 stream；
5. 文档、表格与正文/表格转换处是硬边界；
6. 规范化字符到原始 Markdown 的映射按有序 run 保存于运行期，最终只把接受区间的 source spans 写入 v4。

插入的连接空格没有原始来源。一个接受区间若覆盖该空格，最终 occurrence 使用多个不连续 source spans，
不得伪造覆盖被删除的 Markdown 或页码。

### 6.3 候选、扩展和验真

算法按确定性顺序执行：

```text
规范化 stream
  → 字符 k-gram 与 64-bit rolling hash
  → robust Winnowing 选指纹和 stream offset
  → fingerprint 倒排 posting，只连接不同文档
  → 按文档对、stream 对和位置方向串联邻近 seeds
  → 在 chain 包络附近执行有界局部编辑对齐
  → 接受达到长度和编辑阈值的最大区间
  → 同文档对双侧都被更长结果包含时删除被支配结果
  → item 去重、exact/similar 分组
```

hash 碰撞只能增加候选，最终验真直接读取两端字符串，不把 hash 相等当作证据。候选生成不得先物化同一
fingerprint 的全量笛卡尔积，也不得按两份文档的绝对位置“就近配对”，因为章节换序时会漏掉真实关系。

对一个 fingerprint，设它在各文档的 posting 数为 `n_i`，先只计算、不物化跨文档组合上界
`pair_product = sum(n_i * n_j for i < j)`。

然后按以下固定规则处理：

1. `pair_product <= max_seed_pair_product_per_key` 时，确定性枚举全部跨文档 occurrence pair；
2. 超过时，为每个 occurrence 使用 Winnowing 序列中最近的左右指纹及相对字符间隔组成 context key；超过
   `max_seed_gap_chars` 的一侧使用固定空标记，不使用文档绝对位置；
3. 对相同 context key 重新计算 pair product，未超过单 key 上限的全部枚举；仍超过的标记为 `common_seed`；
4. `common_seed` 不单独发起 chain，但 chain 已由低频或 context seed 建立后，可以按预期 diagonal 区间在
   有序 posting 中二分查询并参与延伸；不得为延伸重新展开全量组合；
5. 完全由 `common_seed` 构成、没有可区分发起锚点的区间不保证召回。这是算法的显式边界，不得宣称零漏召回。
manifest 分别记录原始 `seed_pair_upper_bound`、context 细化后的上界、`common_seed` key/occurrence 数和实际
`seed_pairs_emitted`。`max_seed_pairs` 只累计实际送入 chaining 的 pair，不累计未物化的理论组合数。模板
是否值得律师复核仍属于排序研究；这里的高频规则只控制候选生成，并公开其召回代价。

同一文档对的接受区间按“两侧覆盖字符总数降序、主要 metric、两侧文档和起点”排序。若一个结果的左右
区间都完全包含于此前接受结果，且没有更优主要 metric，则删除被支配结果；只有单侧包含或部分重叠时保留，
并在 manifest 统计重叠。该规则不使用主观模板判断。

规范化文本完全相同的接受区间折叠为一个 item 和跨文档 occurrences，进入 exact group。其余每种规范化
文本成为一个 item，局部对齐成为 item 间直接证据边；再使用现有 maximal-matching star 原则形成
代表中心 similar 组。优先级改为“接受区间长度降序、canonical SHA-256、最早文档与 source 起点、item ID”，
每个成员仍必须有代表直连对齐证据。

### 6.4 显式配置和边界

`LocalReuseConfig` 至少包含：

| 参数 | 含义 |
|---|---|
| `kgram_chars` | 一个字符 seed 的长度 |
| `window_hashes` | Winnowing 窗口包含的连续 seed hash 数 |
| `min_match_chars` | 验真后两侧最短有效字符数 |
| `max_seed_gap_chars` | 同一位置链内相邻 seed 的最大前向间隔 |
| `max_diagonal_drift_chars` | 插入删除导致的两侧 offset 差最大漂移 |
| `alignment_band_chars` | 有界动态规划允许偏离 seed chain 的宽度 |
| `max_edit_ratio` | 验真接受的最大规范化编辑距离比例 |
| `max_seed_pair_product_per_key` | 单个 fingerprint/context key 允许完整枚举的跨文档 pair 上限 |
| `max_seed_pairs` | 跨文档 seed occurrence pair 预算 |
| `max_alignment_candidates` | 进入局部对齐的 chain 预算 |

首轮没有隐式数值默认值。CLI 必须显式给出全部参数，manifest 原样记录安全数值。配置至少满足：

```text
kgram_chars >= 2
window_hashes >= 1
min_match_chars >= kgram_chars + window_hashes - 1
max_seed_gap_chars >= min_match_chars
max_diagonal_drift_chars >= 0
alignment_band_chars > 0
0 <= max_edit_ratio <= 0.5
max_seed_pair_product_per_key > 0
max_seed_pairs > 0
max_alignment_candidates > 0
```

这使研究者可以比较参数组，而不会把未经标注的某组数值写成“最终算法”。某一参数组若要成为 SaaS 默认，
仍需标注实验和产品仓重新批准。

## 7. 查看器与切换行为

### 7.1 运行选择

新运行的算法首先由受控父目录确定，再与 manifest 交叉校验；历史平铺运行才按第 3.3 节的兼容规则识别。
安全 API 将 `algorithm_id` 和父目录内的 `run_id` 作为两个分别校验的标识，不把包含斜杠的相对路径交给
前端或直接拼接到文件系统。运行选择明确返回：

```text
run_date → case_sequence → algorithm → version → concrete run
```

进入一个带 `comparison_id` 的 v4 运行后，页面提供“算法结果”选择器，只列出同一 comparison ID、同一
case ID 且文档摘要集合完全一致的完成运行。摘要比较只在 Python 进程内完成，API 不返回摘要。

切换只是在已经完成的结果目录间导航，不触发计算、不修改结果，也不承诺两套算法都已运行。缺少另一算法时
显示“尚无可切换结果”，不伪造空结果。

### 7.2 共同 API 与类型

现有 groups API 保留 `category=exact|similar`，但字段改为算法无关名称：

- 清单返回 `item_kind`、长度、文档数、位置数和可选 `primary_metric` 摘要；
- exact 详情返回一份 match item 及其全部 occurrences；
- similar 详情返回代表 item、成员 item 和每个成员的直接 evidence；
- evidence 是 TypeScript discriminated union：`score_evidence` 或 `alignment_evidence`；
- metric 返回机器名、中文安全标签、value、threshold 和 direction，前端不再硬编码 Hamming；
- v4 context 以 `occurrence_id` 查询，后端按 source spans 找到相交及相邻 source blocks；
- legacy reader 将 v1–v3 映射到相同逻辑响应，旧 URL 和匿名 ID 继续可用。

API 仍然只允许 GET/HEAD/OPTIONS、只读 SQLite、白名单参数、有界分页、`Cache-Control: no-store`，不返回
路径、摘要或非当前详情的大量文本。

### 7.3 证据详情

`structured_unit + score_evidence` 保持当前代表/成员双栏，但标题从 API metric 得到“SimHash Hamming”。

`aligned_region + alignment_evidence` 显示：

1. 两端来源文档和精确 source spans；
2. 两端参与判定的完整规范化区间；
3. 主要编辑 metric、阈值、匹配长度和附加 coverage；
4. 基于规范 `alignment_ops` 的相同、替换、插入和删除高亮；
5. 两端 spans 相交的 source block 上下文，明确区分“用于匹配的区间”和“原始 Markdown 上下文”。

浏览器不得重新运行另一种 diff 覆盖规范操作。原始 HTML 继续作为转义文本显示，不插入 DOM 执行。

## 8. 预算、验证和研究报告

### 8.1 预算

两套算法分别受当前研究包络约束：单次 300 秒、进程树 4 GiB、结果动态输入 7 倍且绝对不超过 100 MiB。
局部复用另受第 6.4 节的 seed/alignment 预算和临时文件预算。任何超限都产生失败结果，不截断规范匹配、
不在第 6.3 节规则之外继续丢弃 seed，也不只发布已完成文档。

若 alignment ops 使真实 v4 结果无法满足现有结果预算，应报告实际构成并新建设计比较压缩、按需重算或调整
预算，不能在实施中静默省略 diff。

### 8.2 机器验收

1. 未指定算法、comparison ID，或混用另一算法参数时 CLI 明确失败；
2. 同一组合成文档可分别运行两套算法，结果进入各自算法父目录下的不可覆盖运行目录，父目录与 manifest
   算法身份一致且参数完整；
3. `structured-simhash` v4 在冻结合成集和可穷举子集上的 exact 与 verified edge 集等于当前候选；
4. v4 common validator 和两个算法 validator 都能拒绝损坏来源、缺代表边、错误 metric 和错误 alignment op；
5. Winnowing 合成测试覆盖长度恰好 `k+w-2` 与 `k+w-1` 的指纹保证边界、插入删除、OCR 单字错误、重复低熵
   文本、表格硬边界和跨 prose block 区间；高频样本断言理论组合不物化、context key 结果确定、common seed
   不能独立发起 chain，且各层计数口径一致；
6. 局部对齐用独立小规模 oracle 检查接受区间、edit metric 和确定性 tie-break；
7. 打乱输入、seed posting 和临时边插入顺序不改变规范结果；
8. viewer 后端和前端测试覆盖两种算法切换、metric 方向、跨块上下文、alignment diff、缺少对照运行和损坏结果；
9. v1、v2、v3 现有合成结果继续打开，真实历史结果 smoke 前后 SHA-256 不变；
10. Python 测试、前端组件测试和生产构建全部通过，仓库不出现客户文本、大型结果或软链接。

### 8.3 真实用例实验

批准实现后，两套算法使用相同匿名 comparison ID 和逐文档摘要分别运行七个真实用例各 1 次。局部复用参数
必须在运行前记录，不根据看到的单例输出临时修改后只报告有利结果。

报告按算法分别列出：

- source stream、fingerprint、posting、原始/context pair 上界、common seed、实际 seed pair、chain、
  alignment candidate、accepted edge 和 group 数；
- exact/similar、区间长度、编辑 metric、重叠区间和涉及文档数分布；
- 各阶段时间、进程树峰值 RSS、临时产物峰值和结果字节数；
- 表格、OCR 用例和最大 N 文件用例是否完成及其匿名计数；
- 查看器能否切换、定位和展示规范证据。

没有双轴人工标注时，只能称为工程可运行和候选现象，不报告“精度更高”“律师更有用”或“应替换 SimHash”。
后续质量比较继续使用 `0003` 已批准的文本关系 precision/recall、分层指标、Precision@50/200 和律师复核
有效线索/耗时；标注池、阈值选择和留出集须另写 design 批准。

## 9. 实施范围、顺序和验收文件

批准后才进行以下多文件改动：

1. `config.py`、`models.py`：拆分 `RunLimits`、两个 tagged algorithm config 和 v4 item/evidence 对象；
2. `pipeline.py`、`telemetry.py`、`cli.py`：公共运行外壳、显式算法分派、manifest v2 和新 CLI；
3. `storage.py`：v4 writer、common validator 和算法 validator 调用边界；
4. 保留 `simhash.py`、`candidate.py`、`exact.py`、`grouping.py`，让当前路线通过明确 adapter 写入 v4；
5. 新建 `local_stream.py`、`winnowing.py`、`alignment.py`、`local_reuse.py`，只承载已批准的局部复用职责；
6. `viewer/catalog.py`、`viewer/queries.py`、`viewer/server.py`：manifest v2、legacy/v4 明确 reader 和算法切换；
7. `viewer-ui/src/{types,api,app,styles}.ts/tsx/css`：算法维度、证据联合类型、对齐详情和跨块上下文；
8. 更新对应 Python/前端合成测试和 `research/benchmark.py`，再运行第 8 节验证；
9. 根据新鲜结果更新根 README、算法 explanation、schema/reference 和实际运行 guide。

实施依赖顺序固定为：先在不改变当前 SimHash 边集合的前提下完成公共外壳和 v4，再加入局部算法，最后接入
查看器和真实 benchmark。任何一步发现 v4 无法无损表达其中一套算法，应停止并回到新 design，不得增加
未审查的 JSON escape hatch 或算法专用隐藏表绕过共同契约。

## 10. 已知代价与批准问题

- 新结果不再与 v3 物理同构，需要一个明确 legacy reader 和一个 v4 reader；
- 当前 pipeline 拆分会触及 CLI、存储、测试和查看器，风险高于单独增加算法文件；
- 局部区间可能跨块或互相重叠，结果和 diff 体积可能高于段落组；
- Winnowing 对 exact 子串有保证，但对深度改写、密集 OCR 错误没有保证；
- 高频 context 规则避免直接展开笛卡尔积，但完全由 common seed 构成的区间可能漏召回；
- star grouping 保证每个成员有直接证据，但边界略有不同的同源区间可能被拆成多个组；

项目负责人批准本文时，需要同时确认以下整组选择：

1. 保留 `structured-simhash`，新增而不是替换 `local-reuse`；
2. 每次运行只选一种算法，新结果分别写入 `structured-simhash/` 和 `local-reuse/` 的运行子目录，用匿名
   comparison ID 关联，不写入同一数据库；历史平铺结果不迁移；
3. 新运行统一写 schema v4，历史 v1–v3 不迁移并继续只读兼容；
4. 只实现两个显式算法分支和两个读取族，不建立动态插件系统；
5. 局部复用采用连续 prose stream、表格行硬边界、Winnowing、位置链和有界局部编辑对齐；
6. 局部算法所有参数显式提供，本设计不把某组未标注数值定为最终默认；
7. 高频 seed 按“左右 context 细化 → common seed 只延伸不发起”处理，分别记录理论组合数和实际 pair，接受
   完全由 common seed 构成的区间不保证召回；
8. 局部 diff 作为规范证据写入 alignment ops，查看器只展示而不临时改写；
9. 在没有业务标注前，两套算法只做工程与候选现象比较，不决定产品默认。
