# 0020：接入 mdpolish GovDoc 九阶段预处理

## 状态

已批准（2026-08-30）。

`supersedes: 0019-mdpolish-preprocessing`

0019 决定先在独立 pilot 中孵化 GovDoc 清洗规则，成熟后回到本仓新建设计。2026-08-30，
`/home/lihaoze/work/mdpolish-govdoc-pilot` 已冻结并落盘验证九阶段 Pipeline：45/45 份文档成功、零 residual、
输出复跑零修改；完整 Compare A/B 已量化 M11 的收益和 local-reuse 重排代价。因此现在满足“开始设计迁移”的条件。

本文只在获项目负责人明确批准后实施。批准前不安装依赖、不复制代码、不改变 Compare CLI、结果 schema、查看器、
实验产物或真实输入。

## 1. 要解决的问题

当前 `run_compare()` 读取原始 Markdown 后直接执行结构解析。已经成熟的 GovDoc 清洗仍只存在于独立 pilot，导致本仓：

1. 新实验不能稳定复用九阶段清洗结果；
2. Compare 的输入身份没有记录清洗 profile、Modifier 版本和正式 `mdpolish` 版本；
3. 若只把 cleaned 文本直接传给解析器，现有 source span 将变成“清洗后坐标”，无法精确关联回进入清洗前的 Markdown；
4. 若把清洗直接放进每次单算法 `run_compare()`，同一 case 分别运行 structured-simhash、local-reuse 和 hybrid 时会重复
   清洗三次；
5. 若把 pilot 当运行时依赖，会让研究仓依赖另一个开发仓的工作树和固定文件入口。

迁移必须同时解决规则所有权、case 级复用、显式调用、失败语义、运行身份和原文坐标，而不是只在
`_ingest_documents()` 中临时调用一个外部脚本。

## 2. 当前已具备的迁移证据

迁移事实只引用 pilot 已冻结的设计和日期化记录，不把真实产物复制进本仓：

- 九阶段固定顺序为
  `M05 → M17(v2) → M18c(v2) → M18b(v2) → M18a(v2) → M18d → M11 → M19 → M07`；
- 正式 `mdpolish` 为 `0.7.0`，wheel SHA-256 为
  `b81a9a07fa0479854cd21d5a65f0f485cadf2031b5d731c3658ca10a1d72dc09`，要求 Python `>=3.11`；
- 九阶段有 9,011 个精确编辑，45/45 成功、零 residual，输出复跑零修改；
- 九阶段输出为 20,648,038 个 code point，匿名聚合摘要为
  `7529511a29ca6f2412c571225c1c92a0c3f6d464ade5f99b27a9e5548c68e22b`；
- M11 删除目录后 exact 不变，structured-simhash verified edge 减少 2,943、增加 0；
- M11 没有产生跨删除位置的 match、表格变化或正文改写；local-reuse 允许已记录的候选窗口和星形分组重排；
- pilot 当前有 146 项测试，其中 46 项为 M11 独立合成测试。

对应权威材料位于 pilot：

- `research-wiki/design/0011-remove-high-confidence-toc-blocks-and-freeze-pipeline.md`；
- `research-wiki/design/0012-accept-local-reuse-reordering-and-enable-m11.md`；
- `research-wiki/reference/m11-full-compare-ab-2026-08-30.md`；
- `research-wiki/reference/nine-stage-pipeline-audit-and-freeze-2026-08-30.md`；
- `research-wiki/reference/nine-stage-pipeline-landing-2026-08-30.md`。

pilot 的迁移清单重点记录了 0012 新增的 M11 增量。GovDoc-compare 当前尚无其余八项规则，因此本仓实际迁移必须包含
完整九阶段，而不能只复制 M11。

## 3. 目标与非目标

### 3.1 目标

- 在本仓内拥有完整九阶段 GovDoc profile 的规则代码和合成测试，不运行时导入 pilot；
- 只依赖正式发布的 `mdpolish==0.7.0` 公共 API，不复制 `mdpolish` 核心实现；
- 对一个 case 的全部 Markdown 只清洗一次，原子发布不可变 prepared bundle，供该 case 的多种算法共同读取；
- CLI 和 Python API 显式选择原始输入 `none` 或 `govdoc-v1` prepared bundle，结果能够复现实际选择；
- 任一文档清洗失败或不稳定时不发布 bundle，不拿原文静默降级，也不保存 partial output；
- 为清洗后每个保留字符建立回到原始 Markdown code-point 坐标的精确单调映射；
- bundle 和 Compare 结果都记录原始输入、算法实际输入、profile、`mdpolish`、Modifier 版本/顺序和安全聚合计数；
- 保持 Compare 的 Markdown 投影、Unicode 防御性规范化、表格恢复和算法门槛职责不变；
- 用 pilot 当前九阶段输出做迁移等价性验收，不重新复制或提交真实材料。

### 3.2 非目标

本文不授权：

- 新增、删除、调参或重排九个 Modifier；
- 迁移 M01、M02、M03、M04、M06、M08、M16 等未启用规则；
- 迁移 pilot 的固定真实输入发现、report/full JSON、`json-all` 或 reviewer 入口；
- 把 prepared bundle 当作可公开、可提交或面向通用阅读的 cleaned 发布物；
- 修改 exact、SimHash、local-reuse、hybrid 的匹配参数和分组语义；
- 删除 `clean_markdown_line()`、`normalize_text()`、页码过滤或表格容错解析；
- 把清洗后的 Markdown 描述为通用阅读用途的完整原文；
- 支持任意动态 profile、任意 Modifier 插件或运行时从 YAML 拼装规则；
- 在当前 profile 中支持插入新字符、生成正文或无法精确投影的宽替换；
- 修改 GovDoc-SaaS、真实输入或 pilot；提交、推送、创建 PR 或发布。

## 4. 方案比较与决定

| 方案 | 优点 | 主要问题 | 决定 |
|---|---|---|---|
| Compare 运行时调用 pilot | 搬动最少 | 依赖相邻开发仓、工作树和固定路径 | 不采用 |
| 手工生成无 manifest 的 cleaned 文件再交给 Compare | 与现有入口改动小 | 产生无法校验的第二套输入事实，坐标和版本容易脱节 | 不采用 |
| 只迁 M11 | 代码较少 | GovDoc-compare 没有其余八项，不能复现已验证 profile | 不采用 |
| 每个算法运行时各自在内存清洗 | 不需要 prepared 文件 | 同一 case 跑三种算法会重复清洗三次 | 不采用 |
| case 级原子 prepared bundle | 一个 case 只清洗一次，多算法共享完全相同的输入 | 增加敏感缓存、生命周期和校验契约 | 采用 |
| 清洗后只保留 cleaned 坐标 | 实现简单 | 证据无法精确回到原始 Markdown | 不采用 |
| 保存清洗坐标并增加单调来源映射 | 不改变解析器内部坐标，可精确回投原文 | 需要新结果 schema 和 reader | 采用 |

## 5. 依赖、代码所有权与 profile 身份

### 5.1 正式依赖

`pyproject.toml` 增加精确依赖：

```text
mdpolish==0.7.0
```

当前 `GovDoc-SaaS` conda 环境为 Python 3.11.15，尚未安装 `mdpolish`。实施时从正式 GitHub Release 获取上述 wheel，
校验第 2 节 SHA-256 后安装；wheel 和校验文件不复制进仓库。安装后必须验证：

```text
importlib.metadata.version("mdpolish") == "0.7.0"
mdpolish.__file__ 位于当前 conda 环境 site-packages
pip check 通过
```

不使用相邻 `/home/lihaoze/work/mdpolish` 源码树或 `PYTHONPATH` 覆盖正式包。

### 5.2 本仓代码所有权

九阶段项目规则迁入 `src/govdoc_compare/preprocessing/`，成为 GovDoc-compare 自身代码；pilot 不成为包依赖。计划布局：

```text
src/govdoc_compare/preprocessing/
├── __init__.py
├── profile.py
├── source_map.py
└── modifiers/
    ├── __init__.py
    ├── _support.py
    ├── _pollution_support.py
    ├── m05_unwrap_center_div.py
    ├── m07_unescape_hyphen.py
    ├── m11_remove_high_confidence_toc_blocks.py
    ├── m17_remove_known_template_pollution.py
    ├── m18a_remove_low_diversity_cycle.py
    ├── m18b_remove_visual_fill.py
    ├── m18c_remove_repeated_latex_visual.py
    ├── m18d_remove_repeated_html_table_rows.py
    └── m19_unescape_plain_punctuation.py
```

迁移允许修改包名和 import，不允许改变 Modifier ID、版本、参数、检测、保护、编辑范围、reason 或相对顺序。实施记录要
保存迁移前后所需源码的 SHA-256 清单，并通过行为测试证明只是所有权迁移。

### 5.3 固定 profile

首版只提供两个显式选择：

| CLI / API ID | 行为 |
|---|---|
| `none` | 保持当前无 mdpolish 的历史输入语义 |
| `govdoc-v1` | 执行冻结的九阶段，`mdpolish==0.7.0` |

`govdoc-v1` 的身份由 profile ID、profile version `1.0.0`、`mdpolish` 版本、九个 Modifier 的 ID/版本/位置/参数和本仓
实现摘要共同确定。未来升级 `mdpolish` 或改变任一规则必须新增 design 和新 profile 版本；不得让 `govdoc-v1` 随环境中
安装的新版本静默变化。

## 6. 运行流程与失败语义

### 6.1 数据流

```mermaid
flowchart LR
    A[一个 case 的只读原始 Markdown] --> B[prepare: UTF-8 与原始输入预算]
    B --> C[mdpolish govdoc-v1 九阶段]
    C --> D[成功、零 residual、来源映射校验]
    D --> E[原子 prepared bundle]
    E --> F[structured-simhash]
    E --> G[local-reuse]
    E --> H[hybrid-table-prose]
    F --> I[各自原子 Compare 结果]
    G --> I
    H --> I
```

清洗发生在任何结构解析和匹配之前，并与单算法 Compare 运行分开。算法只读取已验证 bundle 中的 prepared Markdown，
不感知 `mdpolish` 对象，也不直接导入 Modifier。一个 bundle 可以先后供三种算法读取；算法失败不删除 bundle，也不影响
同 case 的其他算法继续运行。

### 6.2 显式选择

CLI 增加独立的 case 级准备命令：

```text
govdoc-compare prepare \
  --case-id <case> \
  --preprocessing-profile govdoc-v1 \
  --input DOCUMENT_ID=PATH ...
```

成功后返回不可变 bundle ID 和目录。单算法命令使用互斥输入：

```text
历史基线：govdoc-compare run ... --preprocessing-profile none --input DOCUMENT_ID=PATH ...
九阶段：  govdoc-compare run ... --case-id <case> --preprocessing-profile govdoc-v1 --prepared-bundle <bundle-id>
```

`prepare_documents()` 和 `run_compare()` 的 Python 边界采用相同显式契约；不根据目录、文件名、算法或环境变量猜测
profile。`none` 必须提供原始 `--input` 且拒绝 bundle；`govdoc-v1` 必须提供 bundle ID 且拒绝原始 `--input`。程序只在
`experiments/prepared/<profile>/<case-id>/<bundle-id>/` 解析 bundle，不接受任意目录路径。benchmark 对每个 case 先调用
一次 prepare，再把同一 bundle 传给全部已选择算法。历史 `none` 基线继续直接读取原始输入，不额外复制恒等 bundle。

只有 bundle ID 相同，或 `none` 路径的原始文档摘要集合相同，运行才能成为 viewer sibling。`none` 与 `govdoc-v1` 结果
不能仅因 `comparison_id` 相同而互相切换。

### 6.3 prepared bundle 身份与落盘

新批准目录为：

```text
experiments/prepared/govdoc-v1/<case-id>/<bundle-id>/
├── manifest.json
├── provenance.sqlite3
└── documents/
    ├── d0001.md
    └── ...
```

`documents/` 保存完整 cleaned Markdown，文件名只使用匿名 document ID；`provenance.sqlite3` 保存原始/清洗摘要、九阶段
身份和 source map，不保存原始全文；manifest 只保存安全元数据。

bundle ID 是以下稳定事实的 SHA-256：bundle schema、case ID、按 document ID 排序的原始 SHA-256/字节/字符、profile
ID/version、`mdpolish` 版本、九个 Modifier 的完整身份和 preprocessing 实现摘要。输入内容、顺序、规则或实现变化都会
得到新 ID，不能覆盖旧 bundle。

发布使用现有结果相同级别的 staging、校验和原子 no-replace 语义。目标已存在时只允许完整复核后复用；摘要、普通文件、
权限、数量或 source map 任一不一致都明确失败，不能修补或覆盖。bundle 是包含客户文本的 Git 忽略敏感产物，不提交、
不公开、不复制到 pilot；首版不增加自动清理命令。

### 6.4 失败与不稳定

对 `govdoc-v1`：

- `RunStatus.SUCCESS` 且没有 error/residual 才能进入解析；
- `FAILED`、`UNSTABLE`、Modifier 元数据变化、来源映射失败或版本不匹配都会终止整个 case 的 prepare；
- 不回退原始 Markdown，不使用 `partial_markdown`，不跳过单篇发布不完整 bundle；
- prepare 使用独立 staging；失败只记录安全的 document ID、profile、状态、Modifier ID/版本/位置、
  错误类型和计数，不复制原文、proposal 文本或 expected text。

prepare manifest 独立记录清洗总耗时、原始/清洗字节与字符、成功文档数、proposal/edit 数和各 Modifier 安全聚合。
Compare 自身 elapsed 不混入已经完成的清洗耗时；benchmark 总结分别报告一次 prepare 和各算法耗时，不能把 bundle 复用
写成算法性能提升。

prepare 对原始输入字节和 code point 使用现有 `RunLimits`，prepared 输出再次检查同一尺寸上限。Compare 消费 bundle
时重新验证 prepared 尺寸；block 与 `max_source_block_codepoints` 只按 prepared 解析结果判断。结果字节动态预算继续以
bundle 记录并校验的原始输入字节为基数。

## 7. 清洗坐标到原文坐标

### 7.1 为什么必须单独建映射

结构解析器和现有 source block 都使用传入字符串的 Python code-point 坐标。接入后这个字符串是 prepared Markdown；
直接把这些 offset 当原文 offset，会在第一个删除点之后全部错位。

首版不改解析器的内部坐标。所有 `SourceBlock`、occurrence 和 alignment span 继续使用 prepared 坐标，预处理边界另建
`prepared → original` 映射。

### 7.2 当前九阶段允许的映射形态

当前九阶段在字符来源上只做删除：

- M05、M17、M18a/b/c/d、M11 的 replacement 为空；
- M19、M07 把两字符转义 `\\x` 还原为原来的 `x`，保留字符可映射到 edit 中第二个原始 code point；
- 没有插入、生成或把一个字符改成另一个来源不明字符。

`source_map.py` 在 prepare 阶段从原始恒等映射开始，按 Modifier 阶段和同一 snapshot 的原子 edit batch 更新有序区间；
只保存 `prepared_start/end` 与 `original_start/end` 等长的最大连续片段，不建立每字符 Python 对象数组。验证通过的片段
先写 bundle `provenance.sqlite3`，Compare 发布 v6 结果时再复制该 case 的规范映射事实，不重新计算。

实现必须同时验证：

1. 每个 Change 的 before/after、snapshot SHA-256 和 span 能按阶段重建；
2. 非空 replacement 只允许 M19/M07 的批准“删除反斜杠并保留后一字符”形态；
3. 映射覆盖 prepared Markdown 的每个 code point，片段两侧严格单调且不重叠；
4. 每段 prepared/original 长度相同，映射回原文后字符逐个相等；
5. 原文可以有被删除的间隙，prepared 不能有来源不明字符。

任一未来 Modifier 产生插入、宽替换或不能满足上述不变量时，`govdoc-v1` 明确失败；支持新形态必须新增 profile/design，
不能用邻近字符坐标猜测。

### 7.3 span 投影

一个 prepared 半开 span 可能跨过多个原文间隙，投影结果因此是一个或多个有序 original 半开 span。空白间隙和被删标签
不伪装成 evidence 来源。viewer 和未来 SaaS 消费者可以用原始文档 SHA-256 加这些 original spans 精确定位清洗前文书。

## 8. 结果身份与 schema

### 8.1 保留历史结果

`none` 继续写当前 schema v4（structured/local）或 v5（hybrid），保证已有无清洗基线和 legacy reader 不迁移。

`govdoc-v1` 写新的 schema v6。v6 以 v5 的 `(item_kind, canonical)` 身份约束为共同超集，并增加 preprocessing 事实；三种
算法都可以使用，不再为本次功能再拆两个新 schema。旧 v1—v5 继续只读兼容。

### 8.2 v6 最小新增事实

v6 中现有 `documents` 和 source/occurrence offset 描述 bundle 内的 prepared 算法输入。另从已验证 bundle 复制等价于
以下职责的数据：

```text
preprocessing_documents
  document_id
  original_sha256 / byte_size / codepoint_count
  prepared_sha256 / byte_size / codepoint_count
  profile_id / profile_version
  status / proposal_count / edit_count

preprocessing_modifiers
  position / modifier_id / modifier_version
  parameters_json / applicability

preprocessing_map_segments
  document_id / ordinal
  prepared_start / prepared_end
  original_start / original_end
  content_sha256
```

实际 SQL、索引和外键在实施时按现有 storage 风格写入，但不得改变上述语义。validator 必须检查 profile 身份、文档摘要、
prepared 全覆盖映射、字符相等、单调不重叠、segment 内容摘要、source span 可投影和每个 occurrence 的 original
provenance。prepare 时使用内存中的原始/清洗字符串验证字符相等；发布后的 bundle/result 用 segment 摘要和原始文档摘要
供持有原文的消费者再次核对。

结果不额外嵌入完整原始 Markdown、被删除目录、review JSON 或每条 edit 的原文。原始摘要加 source map 负责关联；
prepared source block 继续负责当前查看上下文，避免为同一文档再存一份完整敏感原文并扩大结果预算。

### 8.3 manifest 与查看器

Compare manifest 顶层引用不可变 bundle ID 和 preprocessing 身份；bundle 与结果文档项都明确区分 `original_*` 与
`prepared_*`，不能继续用含义不明的单个 `sha256/byte_size/codepoint_count`。记录：

- profile ID/version；
- `mdpolish` 版本；
- 九个 Modifier 的 ID、版本、位置和参数；
- preprocessing 实现摘要；
- 每文档原始/清洗摘要和安全计数；
- 原始/清洗聚合尺寸、prepare 耗时和状态；Compare elapsed 与 prepare elapsed 分开。

查看器 catalog/reader/server 支持 v6：默认仍展示 prepared source block；位置 API 同时返回 prepared spans 和由映射表
派生的 original spans，并明确坐标空间。查看器不读取原始输入路径，也不自行重跑清洗。未知 v7 继续拒绝。

## 9. Compare 内现有清理的归属

接入九阶段后，下列职责继续保留：

| 当前处理 | 决定 | 原因 |
|---|---|---|
| `clean_markdown_line()` 的标题、列表、链接、强调投影 | 保留 | 这是 Markdown 到匹配文字的算法投影，不是源文修复 |
| `normalize_text()` 的 NBSP、零宽字符和空白折叠 | 保留 | 防御性规范化，且 M08 未进入九阶段 |
| HTML/GFM 表格识别、恢复、按行提取 | 保留 | 属于 Compare 结构语义，pilot 已明确不修坏表 |
| 页码、纯符号、短文本和最小长度排除 | 保留 | 属于候选资格和算法门槛 |
| M05/M07/M11/M17/M18/M19 对原 Markdown 的精确编辑 | 迁入 preprocessing | 已由 pilot 证明是 profile 级源输入治理 |

首轮不删除任何现有 Compare 清理。若以后证明某项完全被 profile 覆盖，也必须另做等价性设计，不能在迁移中顺手收缩。

## 10. 精确迁移范围

### 10.1 从 pilot 迁入

迁移并改命名空间的最小运行代码：

- 九个已启用 Modifier 文件；
- `_support.py` 和 `_pollution_support.py`；
- 九阶段固定工厂/顺序；
- 对应合成测试：M05、M07、M11、M17 v2、M18 v2/a/b/c/d、M19 和组合幂等测试。

不迁入未启用 Modifier、pilot `__main__.py`、文件发现、artifact 写入、review 构建、README 历史叙述或任何真实产物。

### 10.2 本仓修改面

实施预计修改：

- `pyproject.toml`：精确依赖；
- `src/govdoc_compare/config.py`、`cli.py`：显式 preprocessing 配置；
- `src/govdoc_compare/pipeline.py`、`telemetry.py`：验证并读取 bundle、身份和计数；
- `src/govdoc_compare/storage.py`、`models.py`、`validation.py`：v6 与 source map；
- `src/govdoc_compare/viewer/` 和 `viewer-ui/`：v6 reader 与双坐标位置；
- `src/govdoc_compare/preprocessing/`：case prepare、原子 bundle、profile、映射和九项规则；
- `research/benchmark.py`：每个 case 只 prepare 一次，并把同一 bundle 交给全部已选算法；
- 对应 Python/前端合成测试、README、当前机制 explanation、实际运行 guide 和结果 schema reference。

不得创建 pilot 兼容层、通用插件框架或双份 Modifier 实现。

## 11. 分阶段实施

### 11.1 阶段一：规则迁移与 Python 3.11 等价

1. 安装并验证正式 `mdpolish==0.7.0`；
2. 迁入完整九阶段及合成测试，仅调整命名空间；
3. 建立 `govdoc-v1` 工厂和固定元数据；
4. 在 Python 3.11 下运行所有迁入测试和现有测试；
5. 对 45 份只读原始输入只在内存中运行 profile，输出必须与 pilot 九阶段逐文档 SHA-256 一致，聚合字符数、摘要、
   Modifier 计数和 9,011 个 edit 全部一致；不写 cleaned 或 review 产物。

任何行为差异都必须停止，不能为追平统计修改规则。

### 11.2 阶段二：来源映射与 case bundle

1. 实现删除型 source map 和独立不变量测试；
2. 实现 `prepare_documents()`、CLI `prepare`、失败语义和 bundle schema；
3. 实现内容寻址、staging、原子发布、完整复核后复用以及损坏 bundle 拒绝；
4. 合成测试验证一个 case 只执行一次九阶段，多个算法消费者读取完全相同的 prepared SHA-256；
5. 对七个真实 case 分别生成一个 bundle，逐文档等于 pilot 九阶段，不写 mdpolish review 产物。

### 11.3 阶段三：Compare 结果契约

1. `run_compare()` 接入 `none` 原始输入或已验证 bundle 的互斥边界；
2. 实现 schema v6、validator、result manifest 和 viewer reader；
3. v6 复制 bundle 的 profile/source-map 事实，不重新运行 mdpolish；
4. 合成端到端测试同时验证 prepared 证据与 original spans；
5. `none` 路径的现有 v4/v5 规范结果保持不变；
6. benchmark 对同一 case 的全部算法复用同一 bundle ID。

### 11.4 阶段四：真实只读验收

在现有批准输出目录边界内运行新鲜验证：

- 七个 case bundle 合计 45/45 预处理成功、零 residual，prepared 输出等于 pilot 九阶段；
- 三种算法至少用小型合成输入完成 v6 写入、validator 和 viewer API；
- 用真实七用例运行现有可在默认预算内完成的代表用例，确认全部 sibling 引用同一 case bundle、原始/清洗摘要、
  source map、表格 telemetry 和原子发布；
- 对默认会超时的 local-reuse 用例不再次做无墙钟长跑；迁移输出逐文档等价时复用 pilot 已完成的完整 A/B 结论；
- 输入、pilot、当前历史结果和 GovDoc-SaaS 前后不变；新实验结果只写本仓已忽略目录。

完成后新增日期化迁移 reference，记录版本、源码摘要、匿名聚合、命令、状态、耗时和未验证项。

## 12. 验收条件

全部满足才可以宣称迁移完成：

1. `mdpolish 0.7.0` 来源和 SHA-256 可复核，`pip check` 通过；
2. 完整九阶段 ID、版本、参数、顺序与 pilot 一致；
3. Python 3.11 下迁入合成测试和本仓完整测试通过；
4. 45 份内存输出逐文档等于当前 pilot 九阶段，聚合摘要和 edit 统计一致；
5. 每个真实 case 只发布一个内容寻址 bundle，三种算法复用时不再次运行 mdpolish；
6. 清洗失败/不稳定不会发布部分 bundle、进入匹配或回退原文；
7. 每个 prepared 字符精确映射到原始 code point，所有 evidence span 可得到有序 original spans；
8. 已存在 bundle 只有在逐项完整复核通过后才能复用，损坏或身份冲突明确失败；
9. `none` 的历史 schema 和规范算法结果不变；
10. `govdoc-v1` v6 结果通过公共、算法和 preprocessing validator；
11. viewer 能区分原始/清洗坐标，不能把 prepared offset 标成原文 offset；
12. bundle/result manifest 完整记录 profile、库、Modifier、双输入身份和 bundle ID；
13. 不运行时依赖 pilot，不复制真实数据、pilot artifact 或 wheel；
14. README、explanation、guide 和 schema reference 只在实现通过后更新为当前事实。

## 13. 已知代价

- preprocessing 和最终稳定性复查会增加每个新 case bundle 的首次准备时间；当前 45 份 pilot 单轮 M11 约 14 秒，完整
  九阶段实际耗时以迁移后 Python 3.11 新鲜测量为准；同一 bundle 后续算法运行不再支付清洗时间；
- bundle 会额外落盘一份完整 cleaned Markdown 和 source map，属于敏感缓存并占用磁盘；内容寻址避免同一身份重复写入，
  但首版不自动回收旧 bundle；
- v6 增加 source map 和 profile 元数据，结果与 viewer 代码复杂度上升；
- cleaned 删除合法目录和已确认污染，不是通用阅读原文；
- local-reuse 对合法输入变化仍可能重排候选窗口和持久化 evidence，0012 的接受边界继续生效；
- 当前 profile 只支持可精确追踪的删除型编辑，未来新增插入/宽替换必须先扩展来源模型；
- 私有 Release wheel 使新环境安装需要凭据，但 wheel 不应因此提交进仓库。

## 14. 批准后的权限边界

项目负责人批准本文后，允许在当前 feature 分支按第 10—12 节实施、安装已校验的 `mdpolish 0.7.0` 到
`GovDoc-SaaS` conda 环境，并在只读真实输入和本仓 Git 忽略的 `experiments/prepared/`、现有实验结果目录上完成验证。

批准不包含：覆盖或修改真实输入、删除历史结果、修改 pilot/GovDoc-SaaS、提交、推送、创建 PR、发布 wheel，或把研究
结论直接写成 SaaS 产品契约。任何 schema/source-map 事实与本文不兼容时必须停止并新建设计，不能静默放宽。
