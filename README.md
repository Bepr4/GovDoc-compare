# GovDoc-compare

文书对比（compare）功能的**算法研究项目**。本仓库是独立的研究沙盒，目标是：

1. 吃透旧实现 `GovDoc-Editor/govdoc/compare/` 的对比算法（段落精确匹配、SimHash 近似聚类）；
2. 在真实测试集上复现并度量基线算法的效果与性能；
3. 探索/验证改进算法（阈值、指纹方案、分块策略、大规模场景优化等），为 `GovDoc-SaaS` 的 compare 能力重建提供算法决策依据。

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

每个用例的 `uploads/`（预处理 md）是**对比输入**，`*_reviewed.docx` 是历史输出的审核文档，`review.json`/`summary.json` 等是旧实现的产出。

## 目录结构

```
GovDoc-compare/
├── research/     # 调研笔记：旧算法分析、测试集画像、文献/方案调研
├── experiments/  # 实验脚本与结果：基线复现、度量、算法对比实验
└── src/          # 可复用的实验性算法实现（研究用，非生产代码）
```

## 运行环境

Python 3.11，conda 环境复用 `GovDoc-SaaS`：

```bash
conda run -n GovDoc-SaaS python <script>
```

## 研究纪律

- 本项目代码是**研究代码**，不直接复制进 GovDoc-SaaS；结论以设计文档形式回流到 `GovDoc-SaaS/research-wiki/design/`。
- 测试集只读，实验产出写到本仓库 `experiments/` 下，不回写测试集目录。
- 大文件（如 GB 级 review.json）不进 git，见 `.gitignore`。
