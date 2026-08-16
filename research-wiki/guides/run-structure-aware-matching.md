# 运行两套 compare 研究算法

> **已验证：2026-08-16。更新触发点。** CLI、输出目录、算法参数、benchmark 或安全检查命令改变时，
> 必须同步重验并更新本文。

本指南只运行本仓库研究代码。输入 Markdown 保持只读，结果写入被 Git 忽略的 `experiments/`；不要提交
真实路径、文件名、manifest 或结果库。

## 1. 准备和测试

```bash
conda run -n GovDoc-SaaS python -m pip install --no-deps -e .
conda run -n GovDoc-SaaS python -m govdoc_compare --help
conda run -n GovDoc-SaaS python -m pytest -q
cd viewer-ui && npm ci && npm run test && npm run build && cd ..
```

未设置 `GOVDOC_COMPARE_DATA_ROOT` 时，真实数据测试显示为 skip，不是失败。

## 2. 运行结构化 SimHash

算法和 comparison ID 都没有默认值。输出必须正好位于对应算法父目录下一层，且尚不存在：

```bash
conda run -n GovDoc-SaaS python -m govdoc_compare run \
  --algorithm structured-simhash \
  --comparison-id study-20260816-local-check \
  --case-id local-check \
  --hamming-threshold 10 \
  --input d0001=/read-only/path/a.md \
  --input d0002=/read-only/path/b.md \
  --output experiments/results/structured-simhash/study-v1-local-check-r1
```

## 3. 运行局部复用

局部算法的全部数值参数必须显式提供。下面只是一组可复现实验参数，不是产品默认值：

```bash
conda run -n GovDoc-SaaS python -m govdoc_compare run \
  --algorithm local-reuse \
  --comparison-id study-20260816-local-check \
  --case-id local-check \
  --kgram-chars 16 \
  --window-hashes 8 \
  --min-match-chars 48 \
  --max-seed-gap-chars 256 \
  --max-diagonal-drift-chars 64 \
  --alignment-band-chars 96 \
  --max-edit-ratio 0.20 \
  --max-seed-pair-product-per-key 100000 \
  --max-seed-pairs 5000000 \
  --max-alignment-candidates 250000 \
  --input d0001=/read-only/path/a.md \
  --input d0002=/read-only/path/b.md \
  --output experiments/results/local-reuse/study-v1-local-check-r1
```

两次命令的 `comparison_id` 相同，case 和输入摘要也相同时，查看器才把它们列为可切换对照。ID 只能含安全
字符，不能写客户名、文件名或路径。

成功目录含 `result.sqlite3`、`manifest.json` 和 `summary.json`。安全检查只打印匿名计数和资源指标：

```bash
conda run -n GovDoc-SaaS python research/inspect_result.py \
  experiments/results/local-reuse/study-v1-local-check-r1
```

## 4. 对真实用例运行 sibling benchmark

预计超过一分钟，必须放入可观察 tmux。`--algorithm` 可重复；同一 case/轮次会自动给两种算法生成相同
comparison ID：

```bash
tmux new-session -s govdoc-compare-v4
conda run --no-capture-output -n GovDoc-SaaS python research/benchmark.py \
  --data-root /home/lihaoze/gov_test_data/compare \
  --runs 1 \
  --output-prefix dual-study \
  --algorithm structured-simhash \
  --algorithm local-reuse \
  --hamming-threshold 10 \
  --kgram-chars 16 \
  --window-hashes 8 \
  --min-match-chars 48 \
  --max-seed-gap-chars 256 \
  --max-diagonal-drift-chars 64 \
  --alignment-band-chars 96 \
  --max-edit-ratio 0.20 \
  --max-seed-pair-product-per-key 100000 \
  --max-seed-pairs 5000000 \
  --max-alignment-candidates 250000
```

每个任务使用独立 Python 进程，只打印匿名用例、算法、计数和资源指标。单轮耗时不能表述为均值或稳定性能。

2026-08-16 已用上面同一组参数、`--output-prefix dual-seven` 对七个真实用例的两套算法各尝试一次。结果如下：

| 用例 | `structured-simhash` | `local-reuse` |
|---|---|---|
| `001-2` | 成功，10.58 秒 | 失败，matching 超过 300 秒墙钟预算 |
| `002-21` | 失败，结果字节预算超限 | 失败，block 数超过当前研究包络 |
| `003-10` | 失败，结果字节预算超限 | 失败，matching 超过 300 秒墙钟预算 |
| `004-2` | 成功，2.25 秒 | 成功，135.03 秒 |
| `005-3` | 成功，7.56 秒 | 失败，matching 超过 300 秒墙钟预算 |
| `006-3` | 失败，结果字节预算超限 | 成功，70.84 秒 |
| `007-4` | 成功，4.68 秒 | 失败，matching 超过 300 秒墙钟预算 |

`research/benchmark.py` 当前在任一算法失败后立即结束本次调用。为确保每套算法都被尝试一次，本轮对
`002-21`、`003-10`、`006-3` 分别补跑了仅含 `local-reuse` 的调用；这些补跑不会与已经失败的
`structured-simhash` 结果形成可切换 sibling。只有 `004-2` 的两套完成运行通过 comparison/case/摘要校验，
查看器返回两个 sibling。单轮结果只能说明当前工程包络与性能，不能代替文本关系质量或律师复核价值评估。

首轮三个 `structured-simhash` 结果预算失败的根因是：v4 在删除未成组 item 后没有压实 SQLite，物理文件仍
包含 freelist 空闲页，而预算按整个文件大小计算。发布流程增加 `VACUUM` 后，使用相同算法参数、300 秒时间
预算和 7 倍结果预算，以 `--output-prefix compact-retry` 各重跑一次：

| 用例 | 结果 | 耗时 | 压实后结果 / 预算 |
|---|---|---:|---:|
| `002-21` | 成功 | 115.84 秒 | 86,450,176 / 104,857,600 B |
| `003-10` | 成功 | 55.01 秒 | 52,592,640 / 67,533,725 B |
| `006-3` | 成功 | 4.65 秒 | 6,791,168 / 8,226,582 B |

三个完成数据库的 `PRAGMA freelist_count` 均为 0，`PRAGMA integrity_check` 均为 `ok`。这证明失败属于结果
文件生命周期缺陷，不需要放宽已批准的 7 倍动态预算；首次失败记录仍保留，不把修复后的重跑冒充原运行成功。

## 5. 失败判断

| 退出码 | 含义 |
|---:|---|
| `0` | 完整成功 |
| `2` | 输入、算法身份、目录或配置不合法 |
| `3` | 超出当前研究包络 |
| `4` | 时间、seed/candidate、边、临时空间或结果预算超限 |
| `5` | 算法、存储或内部一致性错误 |

结果预算同时应用 5 MiB 下限、输入字节数 7 倍动态值和 100 MiB 绝对上限。受控失败目录只应包含
`failure.json`。若进程被系统强制终止，确认进程已经退出后再检查对应算法目录内的点前缀 staging 和
`experiments/tmp/compare-*`，不要误删已完成结果。
