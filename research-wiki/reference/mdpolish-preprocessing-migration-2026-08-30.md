# mdpolish 预处理迁移验收（2026-08-30）

> **更新触发点。** `govdoc-v1` profile、prepared bundle 契约、schema v6 或本轮验收结论变化时更新；
> Modifier 行为以代码和测试为权威。本页不保存客户原文、文件名、原文摘要或 manifest。

本轮回答的问题是：pilot 中已经稳定的九阶段清洗能否迁回 GovDoc-compare，并且让三种算法共用一次清洗结果，
而不是每运行一个算法就重新清洗。

## 结论

可以。`govdoc-v1` 已按 design `0020` 落地为 case 级、内容寻址、不可变的 prepared bundle。45 份真实 Markdown
首次清洗后形成 7 个 bundle；之后真实 benchmark 返回 `status=reused`，三种算法读取同一个 bundle 并分别成功
发布 schema v6 结果。当前结论是工程迁移和来源可追溯性通过，不表示 Compare 匹配精度已经改善。

## 迁移等价性

- 依赖固定为 mdpolish 0.7.0；本轮安装的官方 release wheel SHA-256 为
  `b81a9a63682ebf6ba64a4ff18222b0e611f0cd318dd8bfd719bcf6b9a3dc09`，`pip check` 通过；
- 九阶段顺序为 M05 → M17(v2) → M18c(v2) → M18b(v2) → M18a(v2) → M18d → M11 → M19 → M07；
- 迁入的 9 个 Modifier 和 2 个共享 support 源文件逐字节等于 pilot 版本；
- 在单进程串行条件下重跑 45 份文档，45/45 清洗输出与
  `mdpolish-govdoc-pilot/artifacts/v0.7.0` 对应 cleaned 文件逐字节一致；运行用时 178.95 秒；
- 合计 9,011 次编辑、6,388 条 proposal。各阶段编辑数依次为
  5,242、1,937、6、3、87、22、17、458、1,239。

## prepared bundle 落盘

真实只读输入未改动。输出只写入被 Git 忽略的 `experiments/prepared/govdoc-v1/`：

| 项目 | 结果 |
|---|---:|
| case / bundle | 7 / 7 |
| 文档 | 45 |
| 清洗后 UTF-8 字节 | 36,631,563 |
| 清洗后 code point | 20,648,038 |
| 实际目录占用 | 41 MiB |
| 7 个 case 的首次 `prepare_elapsed_seconds` 合计 | 182.96 秒 |

每份清洗文件的字节数、code point 数和 SHA-256 均与 manifest 复核一致。bundle 还保存原文/清洗后身份、九阶段
计数和紧凑 source map；删除内容表现为原文坐标缺口，M19/M07 的窄字符替换可精确投影回原字符。发布使用私有
staging 和原子目录切换；已存在 bundle 必须完整验证后才能复用，损坏时明确失败，不会静默重跑或覆盖。

## Compare 与查看器验收

使用 `006-3` 的既有 bundle，在默认资源预算、单进程、单轮条件下运行：

| 算法 | 结果 | 算法运行用时 | SQLite schema |
|---|---|---:|---:|
| `structured-simhash` | 完成 | 3.70 秒 | 6 |
| `local-reuse` | 完成 | 11.19 秒 | 6 |
| `hybrid-table-prose` | 完成 | 10.40 秒 | 6 |

benchmark 的 prepare 事件为 `reused`；三个 manifest 和 SQLite 保存同一个 profile / bundle identity。真实结果还
发现并修复了两个查看器契约缺口：`sqlite3.Row` 与 tuple 的错误比较，以及 v6 sibling 仍读取旧 `sha256` 字段。
修复后查看器识别出 3 个可切换 sibling，位置 API 返回清洗后坐标和原文区间，不暴露含义不清的坐标字段。

## 验证

```text
conda run --no-capture-output -n GovDoc-SaaS python -m pytest -q
267 passed, 8 skipped

cd viewer-ui && npm test -- --run
11 passed

cd viewer-ui && npm run build
build completed
```

8 个 skip 都是未设置 `GOVDOC_COMPARE_DATA_ROOT` 时的既有真实数据测试。另已运行迁移等价性脚本、7 个 bundle
逐文件完整性检查、真实 schema v6 sibling 检查和 `git diff --check`。实验 bundle、日志、结果库与 benchmark
summary 均留在 `experiments/`，不提交 Git。
