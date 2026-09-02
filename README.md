# GovDoc-compare

文书对比（compare）功能的**算法研究项目**。本仓库是独立的研究沙盒，目标是：

1. 吃透旧实现 `GovDoc-Editor/govdoc/compare/` 的对比算法（段落精确匹配、SimHash 近似聚类）；
2. 在真实测试集上复现并度量基线算法的效果与性能；
3. 探索/验证改进算法（阈值、指纹方案、分块策略、大规模场景优化等），为 `GovDoc-SaaS` 的 compare 能力重建提供算法决策依据。

## 当前阶段

研究仓库的协作与治理基础已建立，三套独立算法已落地并通过合成与契约验收，**真实测试集上当前可见的事实**集中在展示归并和性能边界：

- 协作：根 `README.md`、`CLAUDE.md` 与 `AGENTS.md`（同步镜像）、`research-wiki/README.md`、`.claude/tools/check_agent_docs_consistent.py` 共同维护规则；
- 设计：`research-wiki/design/0002`（旧实现分析）→ `0003`（研究需求）→ `0004`（旧语义兼容基线）→ `0007/0008/0009`（结构感知候选与结果预算）→ `0010`（两种独立算法）→ `0011`（local-reuse 诊断边界）→ `0012`（无上限实验开关）→ `0013`（prose 范围）→ `0014`（融合算法）→ `0015-0018`（SimHash 展示归并与位置惰性派生）→ `0019/0020`（mdpolish 试点边界与正式迁移）→ `0021`（清洗前后两算法完整 A/B）；
- 当前机制：`research-wiki/explanation/structure-aware-matching.md` 描述三套算法怎样共存；
- 已落地能力：基于 mdpolish 0.7.0 的 case 级一次清洗、不可变 prepared bundle 和清洗后位置到原文位置的精确映射；结构感知 Markdown 分块与位置映射；`structured-simhash` / `local-reuse` / `hybrid-table-prose` 三条算法路线；SQLite 单一事实源（原文输入使用 schema v4 / v5，清洗输入统一使用 schema v6）；有界分页、预算熔断、CLI、可生成 sibling 的 benchmark、本地只读结果查看器；
- 已确认的事实：七用例单次运行的性能/分组守恒见 [`research-wiki/reference/`](research-wiki/reference/)；mdpolish 迁移、45 份文档等价性和 schema v6 真实运行见 [`mdpolish-preprocessing-migration-2026-08-30.md`](research-wiki/reference/mdpolish-preprocessing-migration-2026-08-30.md)；清洗前后 `structured-simhash` / `hybrid-table-prose` 的 28 次公平 A/B 见 [`mdpolish-compare-ab-2026-08-30.md`](research-wiki/reference/mdpolish-compare-ab-2026-08-30.md)；
- 运行步骤：`research-wiki/guides/run-structure-aware-matching.md`（三套算法的实际运行、结果检查、sibling benchmark）、`research-wiki/guides/use-local-result-viewer.md`（只读结果查看）。

**当前仍属研究候选，不是产品决策**：未完成律师双轴标注前，运行成功和候选数量不能解释为「精度更高」或「应替换另一算法」。`001-2` / `002-21` 的 `local-reuse` 与 `hybrid-table-prose` 正文分支仍超出默认 300 秒墙钟与 100 MiB 结果预算；正文限定（`0013`）消除了表格局部来源映射热点，但未解决 `001/002` 的正文候选对齐爆炸。完整历史运行口径、匿名计数与诊断边界都仅以 [`research-wiki/reference/`](research-wiki/reference/) 与 [`research-wiki/design/`](research-wiki/design/) 为唯一权威。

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

每个用例的 `uploads/` Markdown 是只读原始输入。选择 `govdoc-v1` 时，本仓库先把整个 case 清洗一次并写入被 Git 忽略的 `experiments/prepared/`，随后三种算法复用同一 bundle；不会回写 `uploads/`。`*_reviewed.docx` 是历史输出的审核文档，`review.json`/`summary.json` 等是旧实现的产出。每个用例目录下有自带 `README.md`，记录来源会话与匹配统计。测试集总目录说明见 `/home/lihaoze/gov_test_data/compare/readme.md`。

## 目录结构

```text
GovDoc-compare/
├── AGENTS.md           # Agent 协作与研究执行规范
├── CLAUDE.md           # AGENTS.md 的同步镜像
├── pyproject.toml      # Python 包和测试配置
├── .claude/tools/      # 轻量静态检查
├── src/govdoc_compare/ # 已批准的研究基线实现
├── experiments/        # 被 Git 忽略的 prepared bundle 与算法结果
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
