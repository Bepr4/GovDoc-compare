# 0012：local-reuse 七用例无墙钟与结果体积上限实验

## 状态

已批准。2026-08-17，项目负责人明确批准按本文实施并运行七个用例。本文自此冻结。

`supersedes: 0011`，只取代 0011 中“本轮不改变 300 秒、结果字节预算和 `002-21` block 包络”的实验边界；
0011 的诊断字段、失败安全、benchmark 连续执行和等价优化结论继续有效。本文不改变普通运行的默认预算。

## 1. 为什么现有预算无法给出七例完整结果

第二轮等价优化将局部对齐吞吐提高约 7 倍，但 `001-2`、`003-10` 和 `007-4` 仍在 300 秒时分别只完成
42.22%、28.44% 和 89.79% 的 alignment candidate。`005-3` 已完成 matching，却因压实后的结果库
26,107,904 B 超过 19,563,530 B 动态预算而失败。

`002-21` 更早在 ingesting 产生 108,209 个 match block，超过默认 100,000 包络，尚未进入 Winnowing。
因此，只关闭时间和结果体积检查仍不能得到七个完成结果。

本轮问题是取得同一实现、同一算法参数下的七例完整工程结果，不是改变候选生成或匹配语义。

## 2. 方案比较

| 方案 | 行为 | 判断 |
|---|---|---|
| 修改 `RunLimits` 默认值 | 所有后续运行都失去当前安全包络 | 否决；一次长实验不应改变普通命令安全性 |
| 把上限设置为一个很大的数字 | 可以运行，但 manifest 无法区分真实预算和人为占位值 | 否决；“未限制”应被明确记录 |
| 增加显式 opt-out，并单独提高 block 包络 | 默认仍为 300 秒和动态结果预算，只有本次命令关闭两项检查 | 采用 |

## 3. 决定

### 3.1 显式关闭两项预算

`RunLimits.timeout_seconds` 和 `RunLimits.max_result_bytes` 接受 `None`：

- `timeout_seconds=None` 时，所有既有 deadline 检查仍被调用，但不抛出墙钟超限；
- `max_result_bytes=None` 时，数据库仍执行校验和 `VACUUM`，记录实际 `result_bytes`，但不计算或检查
  `result_budget_bytes`；
- manifest 的 `config.limits` 将两项写为 JSON `null`，不能伪装成一个很大的有限预算；
- CLI 只通过显式 `--no-timeout` 和 `--no-result-byte-limit` 产生 `None`；两个开关默认关闭；
- `--timeout-seconds` 与 `--no-timeout` 互斥。

本轮不关闭 viewer 单页、默认页、edge spool、seed pair、alignment candidate、输入、单 block、峰值 RSS 或
临时空间预算。这些约束若触发，属于新的实验事实，不能自动继续拆除。

### 3.2 `002-21` 的有限 block 包络

CLI 和 benchmark 增加显式 `--max-blocks`，默认仍为 100,000。本轮统一使用 120,000，能够覆盖已观测的
108,209 个 match block，并保留一个可审计的有限上限；不使用“无限 block”模式。

### 3.3 真实运行契约

- 输入：只读 `/home/lihaoze/gov_test_data/compare/` 中七个匿名用例；
- 算法：只运行 `local-reuse`，沿用 2026-08-16 guide 中的固定参数；
- 重复：每例一次，按 `001` 到 `007` 串行执行，不并行放大内存和磁盘占用；
- 调度：放入可观察 tmux，会话名和输出 prefix 使用 `local-unbounded`；
- 输出：只写 Git 忽略的 `experiments/results/local-reuse/` 和 `experiments/tmp/`；
- 物理磁盘仍是不可取消的边界。启动前检查空间，运行中不删除旧结果，不把大型结果加入 Git。

单轮耗时只报告为本机本次墙钟测量，不表述为稳定性能。结果成功也不代表文本关系质量、律师价值或产品可接受。

## 4. 实施文件

| 文件 | 变更 |
|---|---|
| `src/govdoc_compare/config.py` | 两项限制支持 `None`，保持默认值和其余正数校验 |
| `src/govdoc_compare/telemetry.py` | `None` 时跳过 deadline 抛错 |
| `src/govdoc_compare/pipeline.py` | `None` 时跳过结果字节预算检查，仍记录实际体积 |
| `src/govdoc_compare/cli.py` | 增加两个 opt-out 和 `--max-blocks` |
| `research/benchmark.py` | 验证并转发三个显式运行参数 |
| `tests/` | 覆盖默认仍生效、显式关闭、互斥参数和 benchmark 转发 |

真实运行完成后再更新当前 explanation、guide、reference 和根 README；未完成前不预写成功结论。

## 5. 验收

1. 不带新参数时，300 秒、100,000 blocks 和动态/100 MiB 结果预算行为完全不变；
2. `RunLimits(timeout_seconds=None, max_result_bytes=None)` 通过验证并在 manifest 写入 `null`；
3. 合成测试证明无 timeout 时 deadline 回调不抛错，无结果预算时大于原预算的结果仍可发布；
4. CLI 拒绝同时传入 `--timeout-seconds` 与 `--no-timeout`；
5. benchmark 只在显式请求时向子进程转发 `--no-timeout`、`--no-result-byte-limit` 和非默认 block 上限；
6. Python 全量测试、前端测试、前端构建和协作文档镜像检查通过；
7. 七个真实用例各产生完整的 schema v4 成功目录；若其他保留预算触发，如实记录而不伪装成功；
8. 汇总每例总耗时、matching 子阶段、峰值 RSS、工作量、结果体积和主要结果计数；
9. Git diff 不包含客户文本、路径、manifest、SQLite、日志、大型结果或用户 scratch。

## 6. 风险和停止条件

- 无墙钟上限意味着异常工作量不会自动按时间退出；tmux 日志和诊断计数用于判断是否仍在前进；
- 无结果体积上限不等于磁盘无限。若剩余空间不足以安全完成后续运行，停止调度并报告，不删除既有材料；
- `002-21` 从未进入过 local-reuse matching，其 seed、alignment 和结果规模未知，可能触发仍保留的预算；
- 任何进一步关闭 RSS、seed、candidate、edge spool、页面或输入预算的操作都需要新的明确确认。
