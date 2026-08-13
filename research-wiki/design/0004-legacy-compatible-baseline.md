# 0004：旧语义兼容的 compare 优化研究基线

## 状态

已批准。2026-08-13，项目负责人确认按本文实施旧语义兼容的优化研究基线；本文自此冻结，后续决策变化
须新建设计并用 `supersedes` 指向本文。

本文落实 `0003-compare-requirements.md`，定义下一步要编写的研究代码、算法、物理结果格式、运行边界和
验证方式。它要回答的是：保留旧版“字符 bigram 的 64-bit SimHash、汉明距离阈值 10”判定语义时，
能否通过去重、精确候选索引、有界证据分组和增量存储，解决全叉积、pair 爆炸和巨型 JSON 问题。

本文批准后产生的是**旧语义优化研究基线**，不是最终产品算法。文本相似质量和律师复核价值仍需后续
标注实验验收；GovDoc-SaaS 的 API、权限、任务调度、部署和迁移不在本次实现范围。

## 1. 问题与成功边界

本基线不改变最终 SimHash 距离判定，先隔离验证工程改进的收益。它必须在相同输入和阈值下找到与旧
全叉积相同的**跨文件 SimHash canonical text 边集合**，但不会把所有证据边永久输出给用户。这里先把旧
实现中因同一文本多次出现而重复生成的 occurrence pair 折叠成唯一 canonical text pair；各出现位置仍完整
保存在 occurrences。证据边先在磁盘临时表中参与确定性分组，规范结果只保存 `0003` 要求的代表到成员证据。

本次成功分两层：

- **工程验收**：代码正确、候选召回等价、全套真实用例满足批准后的性能和容量预算；
- **研究验收**：人工标注的文本关系和复核价值指标达到后续 design 确定的门槛。

下一步实现只能完成工程验收和产生标注候选。没有标注结果前，不得宣称算法满足客户效果。

## 2. 方案比较与决定

### 2.1 候选检索

| 方案 | 召回语义 | 复杂度与风险 | 决定 |
|---|---|---|---|
| 旧 NumPy 分块全叉积 | 与旧判定完全一致 | 时间仍为 `sum(p_i*p_j)`；分块只控制峰值 | 仅作小规模 oracle |
| 普通 band LSH | 可能大幅减少候选 | 会漏掉跨 band 分散差异，需先有召回容忍度 | 本轮不采用 |
| 向量 embedding/ANN | 可发现语义改写 | 改变旧语义，引入模型和服务依赖 | 留给后续算法比较 |
| 四分区多索引哈希（MIH） | 对阈值 10 精确召回 | 数据相关；仍可能遇到大桶，但可计数和熔断 | 采用 |

MIH 把 64-bit 指纹切为 4 个连续 16-bit 分区。默认阈值 10 时，查询每个分区中与查询值汉明距离不超过
2 的桶，合并其中的历史文本 ID，再对完整 64-bit 指纹验真。

其召回保证来自鸽巢原理：若完整距离 `d <= 10`，四个分区的距离和也不超过 10；如果每个分区距离都
至少为 3，总距离至少为 12，矛盾。因此至少一个分区距离不超过 2，该 pair 一定会被召回。

默认阈值 10 时，每个 16-bit 分区只需探测：

```text
C(16, 0) + C(16, 1) + C(16, 2) = 137 个桶
```

四个分区共 548 次桶查询。桶命中会重复，单个查询使用临时整数集合去重；文本按稳定顺序逐个“先查询、
后插入”，所以每个无序 pair 最多验真一次。

本设计固定 `simhash_bits=64`、`mih_parts=4`，默认 `hamming_threshold=10`。为保持上述探测半径不变，
研究 CLI 只允许阈值 `0..11`；探测半径取 `floor(threshold / 4)`。若要支持更高阈值或其他分区，应新建设计，
不能仅修改常量。

### 2.2 分组

| 方案 | 问题 | 决定 |
|---|---|---|
| 一条证据边一条结果 | 重现 pair 输出爆炸 | 否决 |
| 无约束连通分量 | `A~B~C` 会暗示 `A~C` | 否决 |
| 完全团/complete-link | 语义强，但构造昂贵，且容易把合理组切碎 | 后续比较 |
| 确定性代表中心组 | 每个成员直接有代表证据，最小证据线性 | 采用 |

分组不要求永久保存全部通过边。临时边图先覆盖所有至少有一条跨文件证据边的 canonical text，再生成
互不重叠的代表中心组。算法见第 6 节；它保证每个组员与代表有直接证据，每个 canonical text 只进入
一个组，选中的永久证据边总数不超过被覆盖顶点数，不随完整边数平方增长。

### 2.3 物理结果格式

| 方案 | 问题 | 决定 |
|---|---|---|
| 单个 JSON | 必须整体构造、解析和重写 | 否决 |
| JSONL 文件族 | 可流式，但关联、唯一约束和分页需另建索引 | 不采用 |
| 单个 SQLite 结果库 | 标准库可用；事务、索引、分页和单份文本天然支持 | 采用 |

规范结果只保存在一个 `result.sqlite3` 中。用户视图通过查询生成，不再永久保存内容重复的完整 review、
summary、blocks 和 match index。临时完整边图使用独立 `edge_spool.sqlite3`，成功或失败后都删除，不属于
规范结果。

### 2.4 依赖与并行

核心运行时只使用 Python 3.11 标准库，包括 `sqlite3`、`hashlib`、`array`、`resource` 和 `tracemalloc`
等，不引入 NumPy、FAISS、数据库服务或模型服务。初版单进程、单线程执行，以保证稳定顺序和清晰的内存
测量。开发测试使用项目已有环境中的 pytest；若环境没有 pytest，安装或改变依赖前另行确认。

## 3. 仓库结构与职责

批准后创建以下真实需要的文件，不创建兼容层或空模块：

```text
pyproject.toml
src/govdoc_compare/{__init__,__main__,cli,config,models,text,exact,simhash,
candidate,edge_spool,grouping,storage,pipeline,telemetry}.py
tests/{fixtures,test_text,test_exact,test_simhash,test_candidate,test_grouping,
test_storage,test_pipeline,test_real_cases}
research/{benchmark,inspect_result}.py
```

| 文件 | 单一职责 |
|---|---|
| `config.py` | 冻结配置 dataclass、校验和预算常量 |
| `models.py` | 纯数据对象；不读写文件、不执行算法 |
| `text.py` | Markdown 分块、来源 spans、旧规范化口径 |
| `exact.py` | canonical text 与跨文件完全相同组 |
| `simhash.py` | 兼容旧版的 64-bit SimHash 与汉明距离 |
| `candidate.py` | 四分区 MIH、候选去重和完整指纹验真 |
| `edge_spool.py` | 临时边表的批量写入和有索引邻接查询 |
| `grouping.py` | 从临时边图构造代表中心组 |
| `storage.py` | 结果 schema、事务、分页查询和 schema version |
| `pipeline.py` | 阶段编排、预算检查、原子完成与失败清理 |
| `telemetry.py` | 阶段计时、计数、RSS 和 manifest |
| `cli.py` / `__main__.py` | 参数解析和退出码，不放算法逻辑 |
| `research/benchmark.py` | 真实用例重复运行和汇总，不被核心包导入 |
| `research/inspect_result.py` | 只读统计检查，不打印客户原文 |

依赖方向固定为：

```text
models/config
  ← text/exact/simhash/candidate/grouping
    ← storage/edge_spool
      ← pipeline
        ← cli/research scripts
```

算法模块不得导入 CLI 或具体测试集路径；`storage.py` 不反向调用候选算法。

## 4. 公共研究接口与配置

### 4.1 Python 入口

```python
@dataclass(frozen=True)
class InputDocument:
    document_id: str
    path: Path

@dataclass(frozen=True)
class CompareConfig:
    hamming_threshold: int = 10
    min_similar_chars: int = 8
    token_hash_cache_size: int = 131_072
    max_documents: int = 21
    max_input_bytes: int = 20 * 1024**2
    max_input_codepoints: int = 10_000_000
    max_blocks: int = 100_000
    max_source_block_codepoints: int = 300_000
    max_candidate_pairs: int = 50_000_000
    max_verified_edges: int = 10_000_000
    max_edge_spool_bytes: int = 1024**3
    max_result_bytes: int = 100 * 1024**2
    timeout_seconds: float = 300.0

def run_compare(
    documents: Sequence[InputDocument],
    output_dir: Path,
    config: CompareConfig,
    *,
    case_id: str,
) -> RunSummary:
    ...
```

`InputDocument.path` 只读；pipeline 不复制源 Markdown。`document_id` 必须匹配 `d[0-9]{4}`、任务内唯一且不得使用客户文件名；调用方负责给出顺序，pipeline 按 `document_id` 排序后运行。

`output_dir` 必须是仓库内 `experiments/results/` 的直接或间接子目录，且自身和从结果根到目标的路径都不能是软链接；edge spool 等工作临时目录只能位于 `experiments/tmp/`，发布 staging 是第 7.1 节规定的唯一例外。
CLI 解析真实路径后再校验边界，拒绝 `..`、已存在目标和输入输出重叠。`case_id` 只允许 `[A-Za-z0-9]`
`[A-Za-z0-9._-]{0,63}`，避免其成为路径片段注入点。

### 4.2 CLI

```bash
conda run -n GovDoc-SaaS python -m govdoc_compare run \
  --case-id 004-2 \
  --input d0001=/read-only/path/a.md \
  --input d0002=/read-only/path/b.md \
  --output experiments/results/004-2-baseline
```

CLI 必须拒绝覆盖已有 `output`。重复实验由 benchmark 为每轮生成新目录，不能通过清空旧目录复用路径。
不提供“自动扫描后把文件名写进 manifest”的快捷方式；真实数据运行脚本在内存中将排序后的路径映射为
`d0001...`，持久化产物只保留匿名 ID、摘要和规模。

退出码：`0` 完成，`2` 输入或配置不合法，`3` 当前研究包络不支持，`4` 预算超限，`5` 算法或存储错误。

### 4.3 配置不变量

- `simhash_bits` 固定为 64，token 固定为 Unicode 字符 bigram；
- `0 <= hamming_threshold <= 11`；默认且历史兼容值为 10；
- `min_similar_chars` 只作用于 similar 层；`len(canonical_text) < min_similar_chars` 时跳过，默认配置保留长度
  恰好为 8 的文本；exact 不应用该过滤；
- 完全相同 canonical text 只进入 exact，不再进入 similar；
- similar 只比较属于不同文档的 canonical text；
- 所有阈值和预算写入 manifest，不从隐式全局配置读取；
- 固定随机种子只用于测试数据和后续抽样，核心算法不依赖随机顺序。

## 5. 文本、精确匹配与指纹

### 5.1 可定位的旧口径分块

`text.py` 实现 `iter_legacy_blocks(source: str) -> Iterator[ParsedBlock]`，复现旧 Markdown 基线：按空行分块、
忽略独立图片和表格分隔行、移除常见 Markdown 标记、表格单行按单元格连接，并折叠旧实现定义的空白。
旧实现先逐行清理，再用一个空格连接块内仍非空的行；原始换行不进入展示文本。

与旧函数不同，新实现必须同时保留来源：

- 清理后仍贡献展示文本的每个原始行产生一个 Unicode code point 半开区间 `source_span`；
- span 是行级来源区间，可包含被清理的 Markdown 标记，不表示展示文本逐字符映射；块间连接空格和表格
  单元格间新增空格没有来源 span，同一块允许包含多个不连续 span；
- `source_spans` 必须有序、不重叠且落在输入长度内；
- 空块不产生 occurrence，但计入解析诊断计数。

首轮只实现旧分块器。结构化分块是下一轮候选方案，不在本次提前抽象插件系统。

### 5.2 字符串池与 exact

展示文本和 canonical text 都进入同一个字符串池；内容相同时复用同一 `string_id`。occurrence 分别引用
展示和 canonical ID，因此不会为“原文/规范化文”固定复制两份相同字符串。

旧 Markdown 分块已经在行级和块级调用 `normalize_text`，旧 exact 又对分块结果调用一次。因此本基线定义 `canonical_text = normalize_text(display_text)`，并用生成 Unicode 文本断言该函数幂等。
默认旧口径下 display、canonical 和 similar 输入内容相同；规则若不再幂等，必须版本化并重新审查等价性。

exact 使用：

```text
canonical_string_id -> document_id -> occurrence_ids
```

覆盖至少两个不同文档时产生一条 exact group，并包含该 canonical text 在相关文档中的全部 occurrences。
只在一个文档内重复的文本不输出 exact group。

进入 similar 候选层前排除全部跨文件 exact canonical text，因此余下每个 canonical text 的 occurrences
只可能属于一个文档；该条件由 pipeline 校验。MIH 在 canonical text 层去重比较，重复 occurrence 不再
制造重复 pair，但最终结果仍能通过 occurrences 找到所有位置。

### 5.3 兼容 SimHash

指纹必须逐 bit 等价于旧实现：

```text
token = text[i:i+2]
hash = little_endian_uint64(md5(token.encode("utf-8"))[:8])
bit_weight += +count if bit set else -count
fingerprint bit = 1 iff bit_weight > 0
```

实现可以使用 `Counter` 合并重复 bigram，并利用
`bit_weight = 2 * set_count - total_token_count` 只累加置位 bit；token hash 使用有上限的 LRU 缓存。
每次运行创建独立缓存，容量由 `token_hash_cache_size` 控制，默认 131,072 条；满载后按 LRU 淘汰，容量及命中/未命中数写入 manifest。
优化须通过随机 Unicode 文本与直译参考实现逐值相等测试；长度小于 2 的文本返回 0，进入 similar 前按第 4.3 节的严格小于规则过滤。

指纹只对未进入跨文件 exact group 的 canonical text 计算。一个 canonical text 若只出现在同一文档多次，
只计算一次指纹并保留全部 occurrences。

## 6. 候选、临时边图与分组算法

### 6.1 MIH 数据结构

内存索引为四个字典：

```python
list[dict[int, array[int]]]
```

字典 key 是 16-bit 分区值，value 是此前插入的 canonical string IDs。按阈值生成距离
`0..floor(hamming_threshold / 4)` 的 XOR mask；默认阈值 10 时共 137 个，运行内缓存为不可变 tuple。

对每个 canonical text，按稳定 `string_id` 顺序：

1. 从四个分区的邻近桶收集此前 ID，单查询集合去重；
2. 排除同文档 ID；
3. `candidate_pairs += 1`，超过预算立即受控失败；
4. 计算完整 64-bit 汉明距离；
5. 距离不超过阈值时批量写入 edge spool；
6. 查询完成后把当前 ID 插入四个精确分区桶。

候选 ID 集合只活到当前 query 结束。禁止积累全任务候选列表或构造二维矩阵。

### 6.2 临时 edge spool

`edge_spool.sqlite3` 的核心表：

```sql
CREATE TABLE edges (
    left_string_id INTEGER NOT NULL,
    right_string_id INTEGER NOT NULL,
    distance INTEGER NOT NULL,
    PRIMARY KEY (left_string_id, right_string_id),
    CHECK (left_string_id < right_string_id)
);
CREATE INDEX edges_by_right ON edges(right_string_id, left_string_id);
```

每批事务写入固定数量边，批大小作为显式参数进入 manifest。写入后同时检查边数、文件字节数和 deadline。
spool 位于 `experiments/tmp/<run-id>/`，不得位于真实测试集或最终结果目录。

### 6.3 确定性、不重叠的代表中心分组

顶点是至少连接一条跨文件证据边的 canonical string。优先级固定为：

```text
canonical 字符长度降序，canonical SHA-256 升序，string_id 升序
```

使用确定性 maximal matching 构造 star partition：

1. 按顶点优先级遍历尚未匹配的顶点 `v`；若存在尚未匹配的邻居，就与优先级最高的邻居配成一条 matching；
2. 第一遍结束后 matching 为 maximal：两个未匹配顶点之间不可能仍有边；
3. 每个未匹配顶点必然邻接至少一个 matching 端点，把它分配给优先级最高的相邻端点；
4. 对每条 matching `(u, v)`，分别记分配给两端的叶集合 `U`、`V`：
   - `U`、`V` 均非空：输出以 `u` 为代表的 `{u}+U` 和以 `v` 为代表的 `{v}+V`；
   - 只有 `U` 非空：输出以 `u` 为代表的 `{u, v}+U`；只有 `V` 时对称处理；
   - 两者均为空：按优先级较高端为代表输出 `{u, v}`；
5. 永久保存每个代表到组员的直接边；如果该边在临时图中不存在，视为内部一致性错误。

这个 star partition 覆盖**所有有证据的 canonical text 顶点**，每个顶点恰好进入一组，每组至少两个成员，
且每个非代表成员都与代表有直接证据。永久证据边总数等于“被覆盖顶点数减组数”。完整临时边数及距离
分布写入 manifest，未选中的边在完成分组后删除。

确定性测试必须证明：打乱临时边插入顺序不改变分组；链 `A~B`、`B~C`、`A!~C` 只有以 B 为代表时
才可形成三成员组；每个顶点恰好属于一组；每个成员到代表的边真实存在且通过阈值。

## 7. 规范结果 SQLite

### 7.1 文件生命周期

pipeline 使用 `tempfile.mkdtemp(dir=output_dir.parent, ...)` 在目标同级原子创建随机 staging，并再次校验
路径边界和软链接。全部检查通过后删除 edge spool，执行 `wal_checkpoint(TRUNCATE)`、切回 DELETE journal、
关闭连接，再原子 rename 为 `output_dir`；rename 前确认目标不存在且禁止覆盖。因此已有输出始终是终态。
任一阶段失败：

- 回滚当前事务；
- 删除 staging 中的结果库、WAL/SHM 和 edge spool；
- 在新的无敏感 staging 中只写不含原文、文件名和路径的 `failure.json`，再原子 rename 为 `output_dir`；
- 不留下可被误认为完整结果的 `result.sqlite3`，也不残留失败的敏感 staging。

### 7.2 schema

结果库设置 `PRAGMA user_version = 1`、启用 foreign keys。核心 schema：

```sql
CREATE TABLE documents (
    document_id TEXT PRIMARY KEY,
    ordinal INTEGER NOT NULL UNIQUE,
    sha256 TEXT NOT NULL,
    byte_size INTEGER NOT NULL,
    codepoint_count INTEGER NOT NULL
);

CREATE TABLE strings (
    string_id INTEGER PRIMARY KEY,
    text TEXT NOT NULL UNIQUE,
    char_length INTEGER NOT NULL,
    utf8_length INTEGER NOT NULL,
    sha256 TEXT NOT NULL
);

CREATE TABLE occurrences (
    occurrence_id INTEGER PRIMARY KEY,
    block_id TEXT NOT NULL UNIQUE,
    document_id TEXT NOT NULL REFERENCES documents(document_id),
    block_index INTEGER NOT NULL,
    display_string_id INTEGER NOT NULL REFERENCES strings(string_id),
    canonical_string_id INTEGER NOT NULL REFERENCES strings(string_id),
    UNIQUE(document_id, block_index)
);

CREATE TABLE occurrence_spans (
    occurrence_id INTEGER NOT NULL REFERENCES occurrences(occurrence_id),
    ordinal INTEGER NOT NULL,
    source_start INTEGER NOT NULL,
    source_end INTEGER NOT NULL,
    PRIMARY KEY(occurrence_id, ordinal),
    CHECK(source_start < source_end)
);

CREATE TABLE exact_groups (
    group_id TEXT PRIMARY KEY,
    canonical_string_id INTEGER NOT NULL UNIQUE REFERENCES strings(string_id)
);

CREATE TABLE exact_group_occurrences (
    group_id TEXT NOT NULL REFERENCES exact_groups(group_id),
    occurrence_id INTEGER NOT NULL REFERENCES occurrences(occurrence_id),
    PRIMARY KEY(group_id, occurrence_id)
);

CREATE TABLE fingerprints (
    canonical_string_id INTEGER PRIMARY KEY REFERENCES strings(string_id),
    simhash64 BLOB NOT NULL CHECK(length(simhash64) = 8)
);

CREATE TABLE similar_groups (
    group_id TEXT PRIMARY KEY,
    representative_string_id INTEGER NOT NULL REFERENCES strings(string_id)
);

CREATE TABLE similar_group_members (
    group_id TEXT NOT NULL REFERENCES similar_groups(group_id),
    canonical_string_id INTEGER NOT NULL REFERENCES strings(string_id),
    PRIMARY KEY(group_id, canonical_string_id),
    UNIQUE(canonical_string_id)
);

CREATE TABLE evidence_edges (
    edge_id INTEGER PRIMARY KEY,
    left_string_id INTEGER NOT NULL REFERENCES strings(string_id),
    right_string_id INTEGER NOT NULL REFERENCES strings(string_id),
    metric TEXT NOT NULL,
    distance INTEGER NOT NULL,
    threshold INTEGER NOT NULL,
    UNIQUE(left_string_id, right_string_id),
    CHECK(left_string_id < right_string_id)
);

CREATE TABLE similar_group_evidence (
    group_id TEXT NOT NULL REFERENCES similar_groups(group_id),
    edge_id INTEGER NOT NULL REFERENCES evidence_edges(edge_id),
    PRIMARY KEY(group_id, edge_id)
);
```

`simhash64` 使用固定 8-byte big-endian BLOB，避免 SQLite signed INTEGER 对最高 bit 的歧义。

### 7.3 ID 和排序

- documents 使用调用方提供的 `d0001...`；
- block ID 由输入摘要、分块器版本和 block index 确定性派生，不含文件名；
- strings 和 occurrences 按确定性输入、块顺序首次出现分配整数 ID；
- exact group 按 canonical 的首次 occurrence 排序，ID 为 `exact-000001...`；
- similar group 按第 6.3 节代表优先级和创建顺序，ID 为 `similar-000001...`；
- 所有查询都带显式 `ORDER BY`，不得依赖 SQLite 默认行顺序。

### 7.4 用户视图查询

初始结构排序是研究基线，不声称等于律师价值排序：

- exact：覆盖文档数降序、canonical 长度降序、group ID；
- similar：覆盖文档数降序、代表长度降序、组内最大距离升序、group ID。

`storage.py` 提供分页查询，每页最大 100，默认主清单对每类别最多取前 200 组；响应始终带总数、页码、
剩余数和 `has_more`。视图按需编码为 JSON，不在任务目录永久重复保存；benchmark 记录编码字节数。

## 8. Pipeline、预算和错误

### 8.1 阶段状态机

```text
created
  → ingesting
  → exact_matching
  → fingerprinting
  → candidate_search
  → grouping
  → validating
  → completed
```

任何阶段只能进入 `failed`，不能跳过失败后继续生成部分结果。进度回调只携带阶段、当前数量、总量和耗时，
不得携带客户文本。

### 8.2 分阶段预算

除 `0003` 的 300 秒、4 GiB 和结果大小外，初版增加保护性上限：

| 指标 | 上限 | 目的 |
|---|---:|---|
| MIH 去重后待验真 pair | 50,000,000 | 限制病态分桶产生的验真工作量 |
| 通过验真的临时证据边 | 10,000,000 | 防止临时图无限增长 |
| edge spool | 1 GiB | 防止占满磁盘 |
| 当前 query 的候选 ID 集 | 未单设条数；受 canonical text 总数 100,000 约束 | 单查询内存有界 |

deadline 从 ingest 前开始，至少每处理 10,000 个候选或一次写入 batch 检查。结果大小预算使用实际
`result.sqlite3` checkpoint 后字节数；不得只统计逻辑 payload。

`candidate_pairs` 是 MIH 命中合并、单 query 去重并排除同文件后送入距离验真的 canonical pair 累计数；`verified_pairs` 是完成距离计算数，`verified_edges` 才是通过边，成功时前两者相等。
50,000,000 虽与旧 `MAX_CANDIDATE_PAIRS` 数值相同，旧常量限制通过阈值的 occurrence pair，本设计限制验真前去重 pair；通过边另受 10,000,000 上限约束。

### 8.3 异常类型

```python
class CompareError(Exception): ...
class InvalidInputError(CompareError): ...
class UnsupportedStudyScaleError(CompareError): ...
class BudgetExceededError(CompareError): ...
class ResultInvariantError(CompareError): ...
```

禁止裸 `except`、吞异常或把内部错误伪装成“无匹配”。manifest 和 failure 只记录具名异常类别、阶段、
匿名计数和安全消息，不写 traceback 中的真实路径；完整 traceback 只输出到本地受控 stderr。

## 9. 运行 manifest 与安全汇总

`manifest.json` 位于被忽略的结果目录，可含文档内容 SHA-256，但不能含文件名、原始路径或文本。结果目录
整体属于敏感运行产物，不提交 Git；只有经过人工检查、剔除逐文档摘要与路径的聚合报告才可能提交。
至少记录：

- schema version、case ID、代码 commit 和工作区 dirty 标记；
- document ID、SHA-256、字节数、code point 数和块数；
- 全部 config、分块器/规范化器/SimHash/MIH/分组器版本；
- Python、SQLite、OS、CPU、物理内存、进程和线程数；
- 各阶段墙钟时间；
- canonical text、exact group、candidate pair、verified pair、通过边、similar group、永久证据边计数；
- result/spool 峰值字节数、进程峰值 RSS、最终状态。

`summary.json` 只含用例匿名 ID、规模桶、计数、时间、内存和字节数，不含逐文档摘要和内容哈希，可以作为
生成小型研究报告的输入。任何准备提交的聚合报告仍需人工检查敏感信息。

真实测试集和历史结果始终只读；所有输出只允许进入本仓库已批准的 `experiments/results/` 与
`experiments/tmp/`。实现不得修改、复制或建立指向外部客户数据的软链接。

## 10. 测试设计

### 10.1 单元测试

| 模块 | 必测行为 |
|---|---|
| text | Markdown 清理与旧输出相等；行级不连续 spans 与合成空格；空块、CRLF、表格、图片、零宽字符 |
| exact | 二次规范化幂等；长度小于 8 仍成组；同文件重复不成组；全部 occurrence 保留、稳定排序 |
| simhash | 与直译旧实现逐值相等；长度 7 跳过而 8 保留；缓存淘汰；Unicode、重复 bigram、最高 bit |
| MIH | 阈值 `0..11` 对随机小集合与暴力结果完全相等；候选无重复、只跨文件 |
| MIH 边界 | 四分区差异为 `3/3/2/2` 的距离 10 pair 必须召回；距离 11/12 边界 |
| grouping | maximal matching 和 star partition；成员均有代表边且只进一组；边输入乱序结果不变；永久边数有界 |
| storage | foreign key、唯一约束、8-byte 指纹、分页稳定、schema version |
| pipeline | 空文档、无匹配、重复块、超长块、预算超限、失败清理、拒绝覆盖输出 |

随机测试使用固定种子并把失败样本最小信息输出到测试临时目录，不写客户数据。

### 10.2 旧语义等价测试

在合成数据和能够在预算内穷举的真实子集上，用独立直译 oracle 生成：

```text
所有跨文件 canonical text pair
  → 排除 exact 和 `len(canonical_text) < min_similar_chars` 的文本
  → 旧 SimHash
  → distance <= threshold
```

MIH 的 verified edge 集必须与 oracle 集合完全相等：漏边 0、多边 0。oracle 只用于测试和小规模研究，
不得被 production-like pipeline 隐式调用。

### 10.3 真实数据集成与 benchmark

`tests/test_real_cases.py` 通过环境变量读取外部根目录，默认缺失时 skip，不硬编码客户文件名。测试只断言
匿名规模、结果不变量和预算，不把原文或历史 JSON 复制到仓库。

全量 benchmark 覆盖 `001-2` 至 `007-4`，七个用例都属于须完整完成的成功路径验收，不预设真实用例走熔断：

- 每个用例运行 3 次，单进程、相同机器条件；
- 预计超过一分钟时使用可观察 tmux 会话；
- `002-21`、`003-10` 必须用于最坏文件数和组合规模验收；
- `006-3` 用于 OCR 分层统计；
- `003-10` 必须报告超长块的指纹耗时与峰值；
- 报告每轮原始数据，不只报告最佳值。

## 11. 实施顺序与文件级验收

批准后按以下顺序实施，每一步通过对应测试后再进入下一步：

1. `pyproject.toml`、`config.py`、`models.py`：建立包和纯契约对象；
2. `text.py`、`test_text.py`：实现可定位旧分块口径；
3. `storage.py`、`test_storage.py`：建立 SQLite schema、事务和查询；
4. `exact.py`、`test_exact.py`：写入 exact groups；
5. `simhash.py`、`test_simhash.py`：证明指纹逐值兼容；
6. `candidate.py`、`test_candidate.py`：证明 MIH 对暴力 oracle 零漏零多；
7. `edge_spool.py`、`grouping.py`、`test_grouping.py`：完成临时图和代表分组；
8. `telemetry.py`、`pipeline.py`、`test_pipeline.py`：预算、原子完成和清理；
9. `cli.py`、`__main__.py`：提供显式安全入口；
10. `research/` 脚本与 `test_real_cases.py`：运行全量 benchmark；
11. 根据新鲜结果更新 README 当前阶段，并建立常青 explanation/reference/guide；未验证命令不提前写 guide。

本轮代码验收必须同时满足：

- 全部单元与集成测试通过；
- MIH 与暴力 oracle 的证据边集合零漏零多；
- 规范结果中每个 similar 成员都有直接代表证据；
- 结果库通过 `PRAGMA integrity_check` 和全部自定义不变量检查；
- 七个真实用例完成三次 benchmark，并达到批准后的 `0003`/本文预算；
- 仓库无客户原文、文件名、历史 JSON、软链接或大型产物；
- 不修改 GovDoc-SaaS、旧仓库和真实测试集。

若任一真实用例因候选、边数或时间预算失败，先报告退化发生在哪一层和真实计数，再新建设计比较索引、
阈值或任务语义；不得为了让测试通过而静默抽样、截断规范结果或放宽预算。

## 12. 已知代价与后续研究

- MIH 保证的是旧 SimHash 阈值语义，不保证这种语义对律师是正确的；
- 阈值 10 较宽，四分区多探测仍可能产生大量候选，实际收益必须由七个用例验证；
- maximal matching + star partition 是有界、可解释的基线，不是已证明最优的业务聚类；
- 旧 Markdown 分块会保留 OCR、表格和超长块问题；本轮先复现，后续再比较多尺度证据区域；
- 结构排序不是复核价值模型，必须通过 `0003` 的双轴标注和 Precision@K 研究；
- SQLite 是研究物理格式，不直接约束 SaaS 将来使用数据库、对象存储还是其他 API。

本设计的价值是建立一个不会再因 pair 和 JSON 结构爆炸、又能与旧距离判定严格对照的研究底座。只有在
该底座完成工程验收并产出真实指标后，才有证据决定继续优化旧语义，还是转向多尺度片段、其他指纹或语义模型。
