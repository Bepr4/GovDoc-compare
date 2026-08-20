# GovDoc-compare

文书对比（compare）功能的**算法研究项目**。本仓库是独立的研究沙盒，目标是：

1. 吃透旧实现 `GovDoc-Editor/govdoc/compare/` 的对比算法（段落精确匹配、SimHash 近似聚类）；
2. 在真实测试集上复现并度量基线算法的效果与性能；
3. 探索/验证改进算法（阈值、指纹方案、分块策略、大规模场景优化等），为 `GovDoc-SaaS` 的 compare 能力重建提供算法决策依据。

## 当前阶段

当前已建立研究仓库的协作与文档治理基础：

- `AGENTS.md` 与 `CLAUDE.md` 提供同步的 Agent 协作规则；
- `research-wiki/` 区分设计记录、当前说明、参考事实、操作指南和临时材料；
- `.claude/tools/check_agent_docs_consistent.py` 检查两份入口规则是否漂移。
- 已只读分析旧 compare 代码、提交历史和历史结果存量，
  `research-wiki/design/0002-legacy-compare-analysis.md` 已批准冻结；
- `research-wiki/design/0003-compare-requirements.md` 已批准研究需求、逻辑契约和暂定验收预算；
- `research-wiki/design/0004-legacy-compatible-baseline.md` 已批准并落实旧语义兼容的优化研究基线；
- `research-wiki/design/0007-structure-aware-matching.md` 已批准并落实结构感知候选：统一 8 字门槛、表格按行
  提取、页码排除、原始 Markdown 定位和 schema v2；`0008` 将动态结果预算调整为输入字节数的 7 倍；
- `research-wiki/design/0009-partial-html-table-recovery.md` 已批准并落实 HTML 表格局部恢复：空行不再连坐
  整表，边界可确定的坏行修复后参与匹配，schema 更新为 v3；
- `research-wiki/design/0010-local-reuse-and-multi-algorithm-results.md` 已批准并落实：保留
  `structured-simhash`，新增不依赖段落边界的 `local-reuse`，两种算法显式选择并分别写入算法父目录；
- `research-wiki/design/0011-local-reuse-performance-diagnostics.md` 已批准并落实：matching 记录六个匿名
  子阶段、DP 格子和 chaining 工作量，失败 schema v3 保留安全进度，benchmark 在单例失败后继续；
- `research-wiki/design/0012-unbounded-local-reuse-full-run.md` 已批准并落实：默认预算不变，
  经显式参数可关闭墙钟和结果字节预算，并为指定实验提高有限 block 包络；
- `research-wiki/design/0013-prose-local-reuse-scope.md` 已批准并落实配置契约：表格整行继续由
  `structured-simhash` 查重，`local-reuse` 显式选择历史 `all` 范围或只处理连续正文的 `prose` 范围；
- `research-wiki/design/0014-hybrid-table-prose-algorithm.md` 已批准并落实第三种独立算法
  `hybrid-table-prose`：一次解析后把完整表格行交给 SimHash、连续正文交给 local-reuse，并原子发布一个结果；
- 新运行统一使用 manifest v2；两条独立算法继续写 schema v4，融合算法使用 schema v5 允许同一文本分别形成
  表格和正文 item；局部复用已经实现连续 prose stream、Winnowing、
  高频 context/common seed、位置链、有界局部编辑对齐、跨块 source spans 和规范 alignment ops；
- 已实现结构感知 Markdown 分块与位置映射、两条算法路线、代表中心分组、SQLite 单一事实源、有界分页、
  预算熔断、CLI 和可生成同 comparison ID sibling 的 benchmark；
- 已实现本地只读结果查看器，可按日期、测试序号、算法和版本选择运行，浏览 exact/similar 组、metric、
  alignment diff 和跨块文档上下文；只有 comparison/case/文档摘要集合一致的运行才允许一键切换；
  可选真实测试集根目录后，以摘要精确匹配并显示输入 Markdown 文件名；前端不接触文件系统，查看器不写回结果，
  也不承担人工标注或产品前端职责；
- 当前 schema v4 `structured-simhash` 还可先固定左右文档，把两侧严格相邻、同类型的行级关系组织为展示片段；
  外层按有序 group ID 序列归并，不同 direct edge 序列作为可切换证据轨道，重复来源位置在轨道内分页。
  `004-2` 的只读复核得到 192 个 Exact 外框和 104 个 Similar 外框；923/181 条原子关系均无丢失、无重复，
  结果库摘要不变。位置派生随后改为只读 unique occurrence 和 direct relation，550 万乘积格不再物化；
  `001-2` Exact 现可在约 8.38 秒、54 MB 峰值 RSS 下形成 1,836 个外框。七用例 Exact 外框净减少 20.6%，
  Similar 净减少 7.4%；但 `005-3` Similar 因同一 group 进入多个不同最大序列而增加 14.4%。该变化不改变
  算法 group、证据或匹配质量；537 个旧实现可派生的文档对类别逐页 JSON 等价，详细匿名证据见
  `research-wiki/reference/simhash-lazy-location-derivation-2026-08-19.md`；
- Python 合成/契约测试、前端组件测试和生产构建通过；2026-08-16 使用指南中的固定参数完成七个真实用例、
  两套算法各一次的首轮工程实验：`structured-simhash` 首轮成功 4/7，另 3 次因 v4 删除后遗留的 SQLite
  空闲页被计入结果字节预算而失败；发布前压实数据库后，三个失败用例按相同参数和预算重跑均成功；
  `local-reuse` 成功 2/7，4 次因 300 秒墙钟预算超限失败，`002-21` 因 block 数超过当前研究包络失败。
  只有 `004-2` 的两套算法同时成功并形成可切换 sibling；该轮 `local-reuse` 用时 135.03 秒，11,828 个
  seed pair 形成 1,393 个 alignment candidate 并接受 201 个区间。随后对六个进入 matching 的用例按原参数
  诊断：banded alignment 在 `001/004/005/007` 占 matching 的 93.9%–97.7%，`006` 占 81.9%；`003` 的
  stream building 与 alignment 分别为 141.82 和 144.11 秒。对齐器稳定只能处理约 65–70 万 DP 格子/秒，
  已确认是首要性能热点。第二轮保持匹配语义，用连续分数行和单字节回溯替代逐格 dict
  与字符串状态；定向微基准和真实运行都显示对齐吞吐约提高 7 倍。`004-2`、`006-3` 降到 22.99
  和 22.94 秒，与优化前的 12 张规范表逐表一致；`005-3` 已在 177.15 秒内完成 matching，但转而
  超出结果字节预算。`001-2`、`003-10`、`007-4` 仍超过 300 秒，说明大候选工作量不能只靠降低
  Python 单格常数解决。详细匿名证据见
  `research-wiki/reference/local-reuse-performance-diagnostics-2026-08-16.md`。2026-08-17 再按相同算法参数显式关闭
  墙钟和结果字节预算，并使用 120,000 block 包络，七个 `local-reuse` 用例首次全部完整成功。
  串行累计约 63 分 27 秒；`001-2`、`002-21`、`003-10` 分别使用 14.62、28.31 和 11.12 分钟。
  `002-21` 结果为 174,219,264 B，峰值 RSS 1,725,935,616 B。完整运行还暴露了支配消除热点：
  `001-2`、`002-21` 的 region filtering 分别使用 214.38 和 292.73 秒。完整证据见
  `research-wiki/reference/local-reuse-unbounded-full-run-2026-08-17.md`。随后在不改变支配判定、排序或结果的
  前提下，支配消除改为只扫描同一 stream pair；5,000 个互不相关 pair 的单次合成微基准从 0.639 秒降至
  0.004 秒。2026-08-19 按 design `0013` 将 `local-reuse` 限定为连续正文后，`002-21` 的 stream building
  从 162.53 秒降到 4.41 秒，alignment candidate 从 175,893 降到 51,401；但 `001-2`、`002-21` 的正文
  alignment 仍超过默认 300 秒。`006-3` 在 11.65 秒完成，所有 occurrence 都来自正文，表格 source block
  仍作为上下文保留。随后按项目负责人要求只取消墙钟限制补跑：`001-2` 在 548.75 秒完成，得到 294 个正文组；
  `002-21` 在 961.36 秒完成匹配、分组和验证，得到 4,882 个正文组，但 122,929,152 B 的结果超过默认
  100 MiB 预算，因而没有发布数据库；完整匿名证据见
  `research-wiki/reference/local-reuse-prose-scope-2026-08-19.md`。同日落实 design `0014` 后，第三种
  `hybrid-table-prose` 在默认预算下运行 `001/002/006`：`001` 在正文 alignment 超时，`002` 在 ingest
  超过 100,000 block 包络，`006` 以 11.66 秒和 5,070,848 B 完成，得到 17 个表格组与 88 个正文组。
  按已批准诊断边界补跑后，`001`、`002` 分别以 626.14 和 1,020.49 秒完成；表格分支只占 3.03 和
  19.58 秒，正文分支仍占 611.52 和 941.34 秒。`002` 融合库为 141,426,688 B，仍超过默认 100 MiB。
  完整匿名证据见 `research-wiki/reference/hybrid-table-prose-real-cases-2026-08-19.md`。

三套算法共存的**代码和合成工程验收已完成**。前两条独立路线保持可运行，融合路线的合成验收已证明两个分支
分别等于 table-only / prose-only oracle、表格边界不会被跨越、同一 canonical 文本可形成两个不同来源的 item，
且任一失败不会发布残缺 SQLite。历史真实结果已证明短内容、已识别页码和表格标签不再进入匹配，
旧版 1,839 个失败表格块已恢复 19,506 个匹配单元，仅 3 处无法确定行归属的内容被排除。但文本关系质量和
律师复核价值没有标注；首轮七用例实验暴露的结果空闲页预算问题已经修复，局部复用仍存在运行时间和研究
包络问题。等价存储优化解决了已完成用例的主要工程常数，但完整七例证明超大对齐工作量、`003-10`
的来源映射、大量 accepted regions 的支配消除和三个用例的结果体积仍超出默认包络。无上限实验只是研究证据，
不构成放宽默认预算的决定。这些运行也没有证明文本关系质量，不能据此宣称算法满足客户效果、
优于 SimHash 或已经成为 SaaS 产品决策。正文限定已经消除表格局部结果和相应来源映射，但还没有解决
`001/002` 的正文候选对齐爆炸，`002` 还超过默认结果体积预算；下一步需先补匿名候选分桶证据，再单独
评审缓存、剪枝或结果表达优化。

融合实验进一步确认：第三种算法解决的是“一个结果同时覆盖表格和正文”，没有解决 `001/002` 的正文性能问题；
`002` 的 7,487 个表格 similar 组还说明完整行 SimHash 自身需要后续质量标注和表格专用研究，不能把新增组数
直接解释成效果提升。

## 关联位置

| 对象 | 路径 | 地位 |
|---|---|---|
| 目标产品（算法最终落地处） | `/home/lihaoze/work/GovDoc-SaaS` | 正在重建，compare 算法选型由本项目输出 |
| 旧算法实现（研究对象） | `/home/lihaoze/work/GovDoc-SaaS/reference/GovDoc-Editor/govdoc/compare/` | 只读参考 |
| 真实测试集 | `/home/lihaoze/gov_test_data/compare/` | 只读；律所真实投标文件 |

## 测试集概况

| 用例 | 文件数 | 主题 | 规模特点 |
|---|---|---|---|
| `001-2` | 2 | 建筑工程投标（创和 vs 腾晖） | 超大匹配量：近似匹配 >120 万对，review.json 5.9GB |
| `002-21` | 21 | 江门中心医院维修服务 | N 文件场景，无历史 JSON 输出，仅有输入 md + 审核 docx |
| `003-10` | 10 | 珠海物业管理服务 | 有完整历史输出（summary/blocks/match_index），可作基线对照 |
| `004-2` | 2 | 汕头内海湾保洁服务采购（招标文件） | 段落规模悬殊（631 vs 2122），匹配 1562 对，完整历史输出 |
| `005-3` | 3 | 鹤山"平安通"服务响应文件 | 大段落量（4k–6k/文件），匹配 1385 对，完整历史输出 |
| `006-3` | 3 | 横琴公文辅助 AI 系统投标（含 OCR） | 含 OCR 噪声，段落规模悬殊（348–5294），匹配 641 对，完整历史输出 |
| `007-4` | 4 | 横琴德智广场改造工程软装采购投标（纯文字） | 纯文字场景，匹配 823 对，完整历史输出 |

每个用例的 `uploads/`（预处理 md）是**对比输入**，`*_reviewed.docx` 是历史输出的审核文档，`review.json`/`summary.json` 等是旧实现的产出。每个用例目录下有自带 `README.md`，记录来源会话与匹配统计。测试集总目录说明见 `/home/lihaoze/gov_test_data/compare/readme.md`。

## 目录结构

```text
GovDoc-compare/
├── AGENTS.md           # Agent 协作与研究执行规范
├── CLAUDE.md           # AGENTS.md 的同步镜像
├── pyproject.toml      # Python 包和测试配置
├── .claude/tools/      # 轻量静态检查
├── src/govdoc_compare/ # 已批准的研究基线实现
├── viewer-ui/          # 本地只读结果查看器前端
├── tests/              # 合成、契约和外部真实用例测试
├── research/           # benchmark 与安全结果检查脚本
└── research-wiki/
    ├── design/         # 获批后冻结的设计记录
    ├── explanation/    # 当前有效机制及原因
    ├── reference/      # 代码无法完整表达的可查询事实
    ├── guides/         # 已验证的操作步骤
    └── scratch/        # 计划、调研和未收敛草稿
```

## 运行环境

Python 3.11，conda 环境复用 `GovDoc-SaaS`：

```bash
conda run -n GovDoc-SaaS python <script>
```

当前可用检查：

```bash
conda run -n GovDoc-SaaS python .claude/tools/check_agent_docs_consistent.py .
conda run -n GovDoc-SaaS python -m pytest -q
cd viewer-ui && npm ci && npm run test && npm run build
```

三套算法的实际运行、结果检查和 sibling benchmark 步骤见
`research-wiki/guides/run-structure-aware-matching.md`；浏览结果见
`research-wiki/guides/use-local-result-viewer.md`。

## 研究纪律

- 本项目代码是**研究代码**，不直接复制进 GovDoc-SaaS；研究结论进入产品前，必须在 SaaS 仓库独立评审并形成其自己的设计记录。
- 测试集只读，实验产出写到本仓库 `experiments/` 下，不回写测试集目录。
- 大文件（如 GB 级 review.json）不进 git，见 `.gitignore`。
