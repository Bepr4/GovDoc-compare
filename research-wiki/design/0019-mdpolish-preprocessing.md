# 0019：mdpolish 前置清洗与稳定适配边界

## 状态

草案，待项目负责人批准。本文获批前只用于讨论方案，不授权修改代码、依赖、运行契约或真实实验。

本文若获批准，只改变“只读 Markdown 直接进入结构解析”的共同输入外壳。`structured-simhash`、
`local-reuse` 和 `hybrid-table-prose` 的候选、验真、分组、metric 与结果预算继续保持现有定义；
历史运行、冻结 design 和真实测试集不修改。

本文范围只包含接入边界和 profile 治理，不凭空批准某组清洗规则。首个非空 profile 的 modifier、参数和顺序必须在
第 7 节表格中补齐证据并经人类确认后，才能与本文实现一起动工；在此之前不得创建只含空 profile 的代码骨架。

## 1. 问题：清洗库会迭代，但 compare 需要稳定证据

当前 pipeline 读取 UTF-8 原文后，直接调用结构解析器。解析器同时完成结构识别、匹配文本抽取和原始位置保留：

```text
只读 Markdown
  → 结构识别
  → Markdown 标记和空白到 match text 的投影
  → 三套匹配算法
  → 原始 Markdown source spans
```

项目希望在结构识别前使用 `mdpolish` 修复 Markdown。`mdpolish v0.6.0` 的公共边界适合这个位置：它只处理
内存字符串，由调用项目选择 `Modifier`、参数和顺序，并以 `success`、`failed` 或 `unstable` 返回结果。
但是直接在 `pipeline.py`、解析器和测试中导入它的模型会产生三类问题：

1. `mdpolish` 仍在迭代，公共类型或组装方式变化会扩散到 compare 的算法、存储和查看器；
2. 清洗会插入、删除或替换字符，清洗后坐标不能冒充原始文书坐标；
3. 如果 modifier 和版本不进入运行身份，相同 algorithm ID 的结果无法知道实际比较了哪份文本。

因此这里要解决的不是“调用一次 `Pipeline.transform()`”，而是建立一个稳定的项目内边界：compare 只依赖自己的
预处理结果契约，`mdpolish` 只是该契约当前唯一的执行引擎。

## 2. 现有“清洗”不能整体迁走

当前相关逻辑按职责分为三类：

| 当前行为 | 实际职责 | 第一轮归属 |
|---|---|---|
| NBSP、零宽字符、CR 和连续空白规范化 | 定义 canonical match text | 保留在 compare |
| 去标题、引用、列表、任务框、链接和强调标记 | 从 Markdown 投影可比较文字，不是修复源文件 | 保留在 compare |
| 忽略独立图片和表格分隔行 | 定义非内容与表格提取语义 | 保留在 compare |
| HTML / Markdown 表格识别、按行提取和坏行恢复 | 定义结构单元和算法边界 | 保留在 compare |
| 页码、纯符号、短文本和解析失败排除 | 定义匹配资格 | 保留在 compare |
| OCR 断行、重复转义或其他可复核的源 Markdown 错误 | 改善进入解析器的文档 | 候选 `mdpolish` profile |

`clean_markdown_line()` 和 `normalize_text()` 当前还参与 local-reuse 的规范字符到原文位置映射。第一轮接入不得先删除
它们，再用一组近似 modifier 猜测复现。只有某项逻辑被证明是源文档修复、由新 profile 等价覆盖，并且三套算法与
位置测试均通过时，后续设计才能讨论删除重复实现。

`mdpolish` 自带的 HTML 实体和布局 modifier 也不能因名称相近就默认启用。当前表格解析器已经解实体并处理部分损坏
HTML；两层处理的组合结果必须先用合成输入和只读真实统计验证。

## 3. 目标与非目标

### 3.1 目标

- 在结构解析前提供显式、确定、失败关闭的 Markdown 清洗；
- 原始输入继续只读，清洗只发生在内存，不生成 sibling Markdown 文件；
- `pipeline.py`、算法模块、存储和查看器不直接依赖 `mdpolish` 类型或异常；
- 精确固定 `mdpolish` 版本，升级时只修改依赖声明、适配层和相应契约测试；
- 项目拥有 profile 的规则、参数、顺序和版本，库升级不能自动改变已批准 profile；
- 保留清洗后 match text 到原始 Markdown code-point 区间的可复核映射；
- manifest 能区分原文身份、清洗后身份、profile、执行引擎和 modifier 身份；
- 保留无清洗基线，使接入前后和不同 profile 可以显式比较。

### 3.2 非目标

- 不把 compare 的结构解析、表格行语义、页码排除或匹配门槛移入 `mdpolish`；
- 不给 `mdpolish` 增加 GovDoc 专用默认规则、文件路径、CLI 或测试数据；
- 不修改或回写 `/home/lihaoze/gov_test_data/compare/` 中的 Markdown；
- 不保存 `mdpolish` 的 Markdown/full review 报告或带原文的 JSON 投影；
- 不把一个 profile 在真实用例上的候选数量变化解释为质量提升；
- 不在一个 Python 环境同时兼容多个 `mdpolish` 版本；旧运行由对应 Git 提交和依赖声明复现；
- 不建立动态插件注册表、配置文件 DSL 或任意第三方预处理器发现机制；
- 不决定 GovDoc-SaaS 的生产清洗接口。

## 4. 方案比较

| 方案 | 优点 | 主要问题 | 判断 |
|---|---|---|---|
| 在 `pipeline.py` 直接组装 `mdpolish.Pipeline` | 初次代码最少 | 外部模型、状态、异常和 modifier 选择扩散；升级影响整个 ingest | 否决 |
| 先批量清洗并写出新的 Markdown，再把新文件交给 compare | 复用当前路径入口 | 复制客户文书、引入清理和权限问题；原始来源断裂 | 否决 |
| 把现有 parser 清理函数搬进 `mdpolish` | 表面上只有一套清理 | 混淆源文件修复与匹配投影；改变已批准算法语义 | 否决 |
| 项目内稳定契约 + 单一 `mdpolish` 适配器 + 显式 profile | 升级影响集中；规则和证据身份清楚；不写中间文书 | 需要组合清洗坐标到原文坐标 | **推荐** |

不为“将来也许换另一套库”设计通用多后端框架。项目内契约只隔离当前真实存在的 `mdpolish` 迭代风险；若未来确有
第二个执行引擎，再根据实际差异新增设计。

## 5. 稳定调用边界

### 5.1 数据流

```mermaid
flowchart LR
    A[原始 UTF-8 Markdown] --> B[输入大小与摘要校验]
    B --> C{preprocessing profile}
    C -->|none| D[identity projection]
    C -->|approved profile| E[mdpolish adapter]
    E --> F[analysis Markdown + source projection]
    D --> F
    F --> G[现有结构解析]
    G --> H[三套现有算法]
    F --> I[投影回原始 source spans]
    H --> J[result.sqlite3]
    I --> J
```

输入字节数、UTF-8 解码、原始摘要和原始规模先校验，再运行清洗。这样清洗不能用缩短文本绕过输入预算，也不能在
非法输入上先产生部分输出。清洗后的 code point 数另受与原始 `max_input_codepoints` 相同的总上限约束，避免
modifier 异常扩张输入。

### 5.2 项目内契约

`pipeline.py` 只接触项目自己的值，建议最小边界为：

```python
@dataclass(frozen=True)
class PreprocessingConfig:
    profile_id: Literal["none", "govdoc-v1"]

@dataclass(frozen=True)
class PreprocessedMarkdown:
    original_markdown: str
    analysis_markdown: str
    profile_id: str
    profile_version: str
    engine_name: str | None
    engine_version: str | None
    modifier_identities: tuple[ModifierIdentity, ...]
    change_count: int
    projection: SourceProjection

def preprocess_markdown(
    source: str,
    config: PreprocessingConfig,
) -> PreprocessedMarkdown:
    ...
```

名称和字段可在实现审查中机械调整，但以下边界固定：

1. `Pipeline`、`RunStatus`、`TransformResult`、`Change` 和 `Modifier` 不得出现在本项目其他模块的签名中；
2. 适配器把外部状态映射为项目自己的成功结果或具名 `PreprocessingError`；
3. 外部异常、`partial_markdown` 和 residual proposal 不得穿过边界进入算法；
4. modifier 的 ID、版本、参数摘要和顺序在适配器内验证后转换成不可变项目值；
5. `none` 不导入或调用 `mdpolish`，并返回精确的 piece-based identity projection，保证现有基线不变。

### 5.3 文件边界

首轮只增加真实需要的两个模块：

| 文件 | 职责 |
|---|---|
| `preprocessing.py` | 项目内 config、结果、错误、source projection 与稳定 facade；不组装外部 modifier |
| `mdpolish_adapter.py` | 唯一允许导入 `mdpolish` 的模块；构造获批 profile，并转换外部结果 |

调用和依赖方向固定为：

```text
pipeline → preprocessing → mdpolish_adapter → mdpolish public API
                     ↓
                config/models
```

`pipeline` 只调用 `preprocessing.preprocess_markdown()`；facade 再按 profile 选择 identity 路径或适配器。
`structured_text.py` 和 `local_stream.py` 只使用 `preprocessing.SourceProjection`，都不能直接 import `mdpolish`。

项目专用 modifier 若首版只有少量函数，放在 `mdpolish_adapter.py` 并使用稳定 ID；不要预建 `profiles/`、`rules/`
目录。只有规则数量和独立测试真实增长后，才用新设计拆目录。

## 6. 原文、清洗文与位置投影

### 6.1 两份文本的职责

| 文本 | 用途 | 是否持久化为独立文书 |
|---|---|---|
| `original_markdown` | 文档摘要、原始上下文、查看器来源和最终 source spans | 只按现有结果 schema 保存命中的必要上下文，不另写文件 |
| `analysis_markdown` | 结构识别、match text 抽取和算法输入 | 不写完整 sibling 文件；只保存现有 schema 所需的匹配文本 |

`documents.sha256`、`byte_size` 和 `codepoint_count` 继续描述原始输入，确保本地查看器仍能按摘要找到只读输入文件。
manifest 另记清洗后 SHA-256 和 code point 数，不能覆盖原始字段。

### 6.2 组合 edit 的投影

`mdpolish v0.6.0` 的实际 change span 属于对应 modifier 开始前的阶段快照，不是统一原文坐标。适配器必须从原文
identity projection 开始，按 modifier position 和批内倒序 edit 重放，得到清洗后 code point 到原始 code point
的单调投影；不能把 final change span 直接当作原文 span。

投影使用有序 run / piece 表示，不建立 `tuple[int]` 形式的全文件逐字符 Python 对象。规则为：

1. 未修改片段保持精确一一映射；
2. replacement 内与 before 可确定对应的字符保留原映射；
3. replacement 新增但无法一一对应的字符映射到该 edit 覆盖的最近原始边界；
4. 一个分析区间投影为去空、排序、合并后的一个或多个原始 `SourceSpan`；
5. source block 的原始上下文取投影 spans 的最小连续包络，match occurrence 仍保存精确的有序 spans；
6. 投影必须保持文档顺序，不能把后出现的分析区间映射到更早原文后又倒退。

首轮 active profile 禁止零长度 source span 的纯插入 edit，也禁止复制、移动或重排原文片段。当前库执行器只负责
安全应用 edit，不证明这些项目级来源不变量；适配器发现违反时必须失败关闭。将来确需纯插入或重排时，应先扩展来源
模型并新建设计，不能给新字符伪造客户原文。

### 6.3 与现有 parser 和 local-reuse 的组合

结构解析器先返回 analysis 坐标。持久化 source block 和 structured occurrence 前，通过 `SourceProjection` 转回
原文 spans，并从原文取 `raw_markdown`。

local-reuse 当前先把 canonical 字符映射到解析输入坐标。接入后分两段组合：

```text
canonical stream offset
  → analysis Markdown offset
  → original Markdown offset
```

第一段继续属于 `local_stream.py`，第二段只使用项目内 `SourceProjection`，不得导入 `mdpolish`。插入的规范连接空格
继续没有原始来源。最终 SQLite 仍只保存原始 Markdown spans，因此首轮不需要改变 result schema v4/v5；如果实现中
无法维持现有 raw string 长度、span 有序和不重叠不变量，应停止并修订设计，而不是悄悄升级 schema。

## 7. Profile、规则身份与首轮确认门

### 7.1 Profile 由调用项目拥有

`mdpolish` 不提供默认流水线，GovDoc-compare 也不从库中动态发现规则。首轮只允许两个显式 ID：

| profile | 语义 | 状态 |
|---|---|---|
| `none` / `identity-v1` | 不修改输入，用于现有基线和 A/B 对照 | 已有行为 |
| `govdoc-v1` | 按本节冻结顺序运行已批准 modifier | **规则清单待确认** |

profile 版本描述完整的 modifier ID、modifier 版本、参数和顺序。任一项变化都产生新的 profile 版本；不能在
`govdoc-v1` 名下静默替换规则。modifier 参数只允许确定性基本值，不读取环境变量、网络、时间或客户路径。

### 7.2 现有候选规则的确认表

实现前必须用合成样例和真实测试集只读匿名计数补齐下表。统计只记录文档数、候选数、实际 change 数、输入/输出长度
与摘要，不记录命中文本、路径或报告：

| 候选 modifier | 要验证的问题 | 当前决定 |
|---|---|---|
| `html_table_entity_unescape@1.0.0` | 与当前 `html.unescape` 组合后是否多解一层、是否改善真实表格文字 | 待证据 |
| `html_table_layout@1.0.0` | 是否只改变布局而不改变任何 match unit；若无算法收益是否不应启用 | 待证据 |
| `mapped_line_join@2.0.1` | GovDoc 有哪些确定映射或本地词典规则；是否误跨段落、列表或表格 | 待规则与证据 |
| GovDoc 项目 modifier | 哪些真实源错误不能由通用 modifier 表达 | 待问题样本 |

若没有一项规则通过确认，首轮不创建 `govdoc-v1`，也不为“已经接入”而提交空适配层。本文保持设计记录，待真实问题
出现后补充或由下一编号 design 取代。

### 7.3 运行选择

CLI 新增显式：

```text
--preprocessing-profile none|govdoc-v1
```

为兼容现有 Python 调用，`run_compare()` 的项目内 config 可以默认 `none`；研究 guide 和 benchmark 新命令必须显式写出
profile，避免读者误以为算法 ID 自带某套清洗。不同 profile 可以使用同一原始输入做 A/B，但不能只比较组数判断质量。

## 8. 依赖固定与升级策略

### 8.1 首次固定

首轮在 `pyproject.toml` 使用 GitHub 不可移动 tag 精确固定：

```toml
dependencies = [
    "mdpolish @ git+https://github.com/Bepr4/mdpolish.git@v0.6.0",
]
```

不使用 `main`、`>=0.6` 或未固定分支。运行时通过发行元数据确认安装版本为 `0.6.0`，并把版本写入 manifest。
`mdpolish` 核心在该版本只依赖 Python 标准库；首个 profile 未获批准使用 lexical/frequency backend 前，不安装 extras。

现有 guide 的 `pip install --no-deps -e .` 不会安装新依赖。实现时改为从本项目 `pyproject.toml` 安装，版本只在依赖声明
维护一份；guide 不再复制另一份可漂移的版本号。

### 8.2 升级只穿过适配层

升级 `mdpolish` 时执行以下顺序：

1. 阅读新版本公共变更并修改唯一依赖 pin；
2. 只在 `mdpolish_adapter.py` 适配 API，不把兼容分支散到算法模块；
3. 运行外部状态、edit 重放、modifier 身份和错误映射契约测试；
4. 对合成 corpus 比较 analysis Markdown、projection 和匿名 manifest；
5. 对只读真实输入比较逐文档 analysis SHA-256、change 数和 match-unit 匿名计数；
6. 若任一输出或投影改变，新建 profile 版本并重新做算法 A/B；不得宣称“只是依赖升级”；
7. 若输出完全相同，profile 语义版本可以不变，但 manifest 仍记录新的 engine 版本；
8. 运行全量 Python、前端、构建和协作文档检查。

本仓不同时安装新旧两个库版本，也不实现运行期版本分派。复现旧运行时使用产生该结果的 GovDoc-compare Git 提交，
由当时的 `pyproject.toml` 恢复依赖。

## 9. 运行身份、manifest 与失败语义

### 9.1 manifest v2 的兼容扩展

新运行在现有 manifest v2 增加运行级受控对象，并在既有 documents 条目中增加逐文档清洗身份：

```json
{
  "preprocessing": {
    "profile_id": "govdoc-v1",
    "profile_version": "1.0.0",
    "engine": {"name": "mdpolish", "version": "0.6.0"},
    "modifiers": [
      {"id": "example.modifier", "version": "1.0.0", "parameters_sha256": "..."}
    ]
  },
  "documents": [
    {
      "document_id": "d0001",
      "sha256": "原始输入摘要",
      "analysis_sha256": "清洗后摘要",
      "analysis_codepoint_count": 98,
      "preprocessing_change_count": 1
    }
  ]
}
```

原始 `byte_size`、`codepoint_count` 和其他既有 documents 字段继续保留，示例只省略未变化字段。字段名可在实现时与
现有 telemetry 机械对齐，但必须保存上述身份。参数使用确定性规范编码后的摘要；若参数本身只是
安全小型枚举和数值，也只能通过查看器白名单显式暴露，不能把任意对象或自由文本直接序列化。

历史 manifest v2 缺少 `preprocessing` 时解释为 `none/identity-v1`。这是向后兼容扩展，不改写历史文件。
查看器只有在 comparison ID、case ID、原始文档摘要集合、analysis 摘要集合和 preprocessing profile 身份都相同时，
才允许 sibling 切换。engine 版本不同但 profile 与 analysis 摘要完全一致的结果是否并列展示，可以保守拒绝；首轮按
engine 版本也相同处理。

### 9.2 失败关闭

只有 `success` 且投影不变量通过时，analysis Markdown 才能进入 parser：

- `failed` 映射为 `PreprocessingError`；
- `unstable` 同样失败，不自动重复执行，不使用 `partial_markdown`；
- residual proposal、before/after、完整报告和异常 repr 不写入 `failure.json`；
- 失败文件只增加白名单 `preprocessing_documents_started/completed`、`preprocessing_changes` 和耗时；
- `mdpolish` 的错误消息即使设计为 source-safe，也不未经本项目白名单直接持久化。

失败仍只留下一个安全 `failure.json`。如果新增字段无法由现有 failure schema v3 兼容表达，实现前必须修订本文并明确
升级，而不是写入未声明的自由对象。

## 10. 实施文件与顺序

首个非空 profile 获批后按依赖顺序实施：

1. `pyproject.toml`：固定 `mdpolish v0.6.0`；
2. `config.py`、`preprocessing.py`：项目内 profile config、结果、错误和 piece-based source projection；
3. `mdpolish_adapter.py`：组装第 7 节获批规则，转换 status、change、版本和 modifier 身份；
4. `structured_text.py`、`local_stream.py`：组合 analysis 坐标与原文投影，不改变 canonical 清理和算法门槛；
5. `pipeline.py`、`telemetry.py`：原始预算后执行清洗，保存原始/分析身份、耗时和安全失败计数；
6. `cli.py`、`research/benchmark.py`：显式 profile 参数和同输入 A/B 调度；
7. `viewer/catalog.py`：校验安全 preprocessing identity，并把 profile 纳入 sibling 条件；
8. 合成测试：identity 零变化、每种 edit、跨 modifier 坐标、CR/LF/CRLF、Unicode、失败/unstable、投影不变量、
   manifest 白名单和 sibling 隔离；
9. 现有三套算法契约测试：`none` 的 SQLite 规范结果与接入前逐字节一致；
10. 只读真实实验：固定输入分别运行 `none` 与获批 profile，记录环境、参数、耗时、匿名变化和位置抽查；
11. 实现和验证完成后更新 `explanation/structure-aware-matching.md`、运行 guide 与根 README；
12. 运行 Python 全量测试、前端测试/构建、文档镜像检查和 `git diff --check`。

不修改冻结的 `0004`、`0007`、`0010` 或 `0014`。若本设计获批，它作为新的时间点记录变化；常青 explanation 描述
当前实现，根 README 只在能力真实落地后更新。

## 11. 验收条件

1. `none` profile 对所有合成测试产生与接入前相同的 match text、source spans、SQLite 与 manifest 既有字段；
2. 除 `mdpolish_adapter.py` 外，`src/govdoc_compare/` 不 import `mdpolish`；
3. 已批准 profile 的 modifier ID、版本、参数摘要和顺序在 config、运行和 manifest 中一致；
4. `failed`、`unstable`、纯插入、重排或投影倒退均失败关闭，不向 parser 传入 partial output；
5. replacement、删除、跨多个 modifier、混合换行和 Unicode 合成输入能把 match occurrence 投影回正确原文；
6. source block raw Markdown 与原始输入对应包络逐字符一致，occurrence spans 有序、非空且不越界；
7. local-reuse 的规范字符经 analysis → original 两段映射后仍满足现有 validator；
8. 原始输入预算在清洗前执行，analysis Markdown 另有总 code-point 上限，清洗耗时计入公共 deadline；
9. manifest 缺失 preprocessing 的历史 v2 继续可读；不同 profile 或 engine 版本不形成可切换 sibling；
10. Git 不包含清洗后的客户 Markdown、mdpolish review、命中文本、真实路径、SQLite 或大型实验产物；
11. 首个 active profile 有合成证据、真实只读匿名计数和人工位置抽查，未完成质量标注时不声称精度改善；
12. Python 全量测试、前端测试、前端构建、协作文档镜像检查和 `git diff --check` 通过。

## 12. 待批准选择

1. 采用“项目内稳定契约 + 唯一 mdpolish 适配器”，不在算法模块传播外部类型；
2. 精确固定 `mdpolish v0.6.0`，profile 和 engine 分别版本化，升级不跟随 `main`；
3. 保留现有 parser 清理作为匹配投影；`mdpolish` 只处理经证据批准的上游源文档修复；
4. 保留 original / analysis 双文本职责，通过 piece-based 单调投影把证据落回原文；
5. 保留 `none` 基线，清洗 profile 在 CLI、benchmark、manifest 和 sibling 身份中显式出现；
6. `failed` / `unstable` / 不可证明来源的 edit 全部失败关闭，不保存 partial output；
7. 首个 `govdoc-v1` modifier 清单在第 7.2 节证据完成后另行确认；清单为空时不实施空接入层。
