# 运行三套 compare 研究算法

> **已验证：2026-08-30。更新触发点。** CLI、preprocessing profile、输出目录、算法参数、benchmark 或安全检查命令改变时，
> 必须同步重验并更新本文。

本指南只运行本仓库研究代码。输入 Markdown 保持只读，结果写入被 Git 忽略的 `experiments/`；不要提交
真实路径、文件名、manifest 或结果库。

## 1. 准备和测试

```bash
mdpolish_tmp_dir="$(mktemp -d)"
gh release download v0.7.0 \
  --repo Bepr4/mdpolish \
  --pattern 'mdpolish-0.7.0-py3-none-any.whl' \
  --dir "$mdpolish_tmp_dir"
sha256sum "$mdpolish_tmp_dir/mdpolish-0.7.0-py3-none-any.whl"
conda run -n GovDoc-SaaS python -m pip install \
  "$mdpolish_tmp_dir/mdpolish-0.7.0-py3-none-any.whl"
conda run -n GovDoc-SaaS python -m pip install --no-deps -e .
conda run -n GovDoc-SaaS python -m govdoc_compare --help
conda run -n GovDoc-SaaS python -m pytest -q
cd viewer-ui && npm ci && npm run test && npm run build && cd ..
```

GitHub 仓库需要当前 `gh` 已有读取 release 的权限；wheel 的预期 SHA-256 见迁移验收记录。`pyproject.toml`
仍固定要求 `mdpolish==0.7.0`，不能拿其他本地版本冒充。

未设置 `GOVDOC_COMPARE_DATA_ROOT` 时，真实数据测试显示为 skip，不是失败。

### 1.1 一个 case 只清洗一次

下面把两份只读 Markdown 作为一个匿名 case 清洗。`document_id` 必须稳定且不含文件名信息：

```bash
conda run -n GovDoc-SaaS python -m govdoc_compare prepare \
  --case-id local-check \
  --preprocessing-profile govdoc-v1 \
  --input d0001=/read-only/path/a.md \
  --input d0002=/read-only/path/b.md
```

成功输出 `bundle_id`。首次运行把清洗后的完整 Markdown 和 provenance 写入
`experiments/prepared/govdoc-v1/local-check/<bundle-id>/`；相同输入再运行返回 `status=reused`，不会重新执行
Modifier。该目录含真实文书派生内容，只供本机研究，已被 Git 忽略，不提交也不自动清理。

后面的单次算法命令都使用这一个 `<bundle-id>`。如果只想复现未清洗历史结果，则改用
`--preprocessing-profile none` 和原来的多个 `--input`；`none` 与 `--prepared-bundle` 不能混用。

## 2. 运行结构化 SimHash

算法和 comparison ID 都没有默认值。输出必须正好位于对应算法父目录下一层，且尚不存在：

```bash
conda run -n GovDoc-SaaS python -m govdoc_compare run \
  --algorithm structured-simhash \
  --preprocessing-profile govdoc-v1 \
  --prepared-bundle <bundle-id> \
  --comparison-id study-20260816-local-check \
  --case-id local-check \
  --hamming-threshold 10 \
  --output experiments/results/structured-simhash/study-v1-local-check-r1
```

## 3. 运行局部复用

局部算法的 stream 范围和全部数值参数必须显式提供。design `0013` 的正文候选使用 `prose`；需要复现
2026-08-17 及更早的正文加表格基线时改为 `all`。下面只是一组可复现实验参数，不是产品默认值：

```bash
conda run -n GovDoc-SaaS python -m govdoc_compare run \
  --algorithm local-reuse \
  --preprocessing-profile govdoc-v1 \
  --prepared-bundle <bundle-id> \
  --comparison-id study-20260816-local-check \
  --case-id local-check \
  --stream-scope prose \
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
  --output experiments/results/local-reuse/study-v1-local-check-r1
```

两次命令的 `comparison_id` 相同，case 和输入摘要也相同时，查看器才把它们列为可切换对照。ID 只能含安全
字符，不能写客户名、文件名或路径。

### 3.1 运行表格/正文融合算法

融合算法必须显式给出 Hamming 阈值和全部 local-reuse 数值参数，但不接受 `--stream-scope`：正文范围固定为
`prose`，表格固定按完整行进入 SimHash。

```bash
conda run -n GovDoc-SaaS python -m govdoc_compare run \
  --algorithm hybrid-table-prose \
  --preprocessing-profile govdoc-v1 \
  --prepared-bundle <bundle-id> \
  --comparison-id study-20260819-local-check \
  --case-id local-check \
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
  --max-alignment-candidates 250000 \
  --output experiments/results/hybrid-table-prose/study-v1-local-check-r1
```

使用 `govdoc-v1` 时三种算法都写 schema v6；使用 `none` 时前两种算法写 v4、融合算法写 v5。组 ID 的 `table-` / `prose-` 前缀和查看器中的“表格 SimHash”/“正文局部复用”
标签说明证据来源；不能把两种 metric 换算成一个相似度。

成功目录含 `result.sqlite3`、`manifest.json` 和 `summary.json`。安全检查只打印匿名计数和资源指标：

```bash
conda run -n GovDoc-SaaS python research/inspect_result.py \
  experiments/results/hybrid-table-prose/study-v1-local-check-r1
```

## 4. 对真实用例运行 sibling benchmark

预计超过一分钟，必须放入可观察 tmux。`--algorithm` 可重复；同一 case/轮次会自动给所选算法生成相同
comparison ID：

```bash
tmux new-session -s govdoc-compare-study
conda run --no-capture-output -n GovDoc-SaaS python -m research.benchmark \
  --data-root /home/lihaoze/gov_test_data/compare \
  --runs 1 \
  --output-prefix compare-study \
  --preprocessing-profile govdoc-v1 \
  --algorithm structured-simhash \
  --algorithm local-reuse \
  --algorithm hybrid-table-prose \
  --hamming-threshold 10 \
  --stream-scope prose \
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

benchmark 对每个 case 先 prepare 一次，再把同一个 bundle ID 交给全部算法和轮次；已有 bundle 直接复用。
准备耗时与算法耗时分开记录。每个算法任务使用独立 Python 进程，只打印匿名用例、算法、计数和资源指标。
单轮耗时不能表述为均值或稳定性能。

2026-08-16 使用未清洗输入（现在对应 `--preprocessing-profile none`）、相同数值参数和当时隐含的
`stream_scope=all`、`--output-prefix dual-seven`，对七个真实用例的
两套算法各尝试一次。结果如下：

| 用例 | `structured-simhash` | `local-reuse` |
|---|---|---|
| `001-2` | 成功，10.58 秒 | 失败，matching 超过 300 秒墙钟预算 |
| `002-21` | 失败，结果字节预算超限 | 失败，block 数超过当前研究包络 |
| `003-10` | 失败，结果字节预算超限 | 失败，matching 超过 300 秒墙钟预算 |
| `004-2` | 成功，2.25 秒 | 成功，135.03 秒 |
| `005-3` | 成功，7.56 秒 | 失败，matching 超过 300 秒墙钟预算 |
| `006-3` | 失败，结果字节预算超限 | 成功，70.84 秒 |
| `007-4` | 成功，4.68 秒 | 失败，matching 超过 300 秒墙钟预算 |

`research/benchmark.py` 现在会在单个运行失败后继续尝试本次选择的其他算法、轮次和用例，并在全部结束后
统一返回非零。每个失败仍是独立失败结果，不会与完成运行形成可切换 sibling。上表记录的是修改调度行为前
的首轮事实：当时对 `002-21`、`003-10`、`006-3` 分别做过仅含 `local-reuse` 的补跑，只有 `004-2` 的两套
完成运行通过 comparison/case/摘要校验。单轮结果只能说明当前工程包络与性能，不能代替文本关系质量或
律师复核价值评估。

### 4.1 读取性能诊断

local-reuse 成功 manifest 和失败 schema v3 都会保存匿名 `component_seconds` 与工作量计数。排查 300 秒
超时时先看最后一个子阶段，再结合：

- `alignment_cells`、`alignments_completed` 和 `alignment_candidates` 判断局部对齐完成比例；
- `current_alignment_*` 判断是否停在一个长窗口内部；
- `chain_*_scanned` 与 `chain_endpoint_candidates` 判断位置链范围查询成本；
- `stream_chars` 与 `stream_building` 判断来源映射成本。

失败目录仍只能包含 `failure.json`，不得为了调试保留 staging 数据库或打印原文。2026-08-16 使用本指南固定
参数得到的首轮诊断与计数口径见
`../reference/local-reuse-performance-diagnostics-2026-08-16.md`。

同日的第二轮等价存储优化沿用上述参数和单进程、单线程、300 秒条件。`004-2` 和 `006-3`
分别在 22.99 秒和 22.94 秒完成，规范数据库与优化前逐表一致。`005-3` 在 177.15 秒内完成
matching，但结果字节预算超限；`001-2`、`003-10` 和 `007-4` 仍超时。这些是单次实验事实，不是
性能保证；完整子阶段和工作量见上述 reference。

### 4.2 显式运行无墙钟和结果字节上限实验

`--no-timeout` 和 `--no-result-byte-limit` 只用于经 design 批准的长时研究。它们不关闭内存、seed、
candidate、edge spool、页面体积或物理磁盘边界。`--max-blocks` 默认仍为 100,000；下面的 120,000
是 design `0012` 为覆盖 `002-21` 已观测 108,209 blocks 选择的有限包络。

2026-08-17 实际验证的七例串行命令为：

```bash
tmux new-session -d -s govdoc-local-unbounded \
  "cd /home/lihaoze/work/GovDoc-compare && \
  conda run --no-capture-output -n GovDoc-SaaS python -m research.benchmark \
    --data-root /home/lihaoze/gov_test_data/compare \
    --runs 1 \
    --output-prefix local-unbounded \
    --preprocessing-profile none \
    --algorithm local-reuse \
    --stream-scope all \
    --no-timeout \
    --no-result-byte-limit \
    --max-blocks 120000 \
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
    > experiments/tmp/local-unbounded-20260817.log 2>&1"
```

运行前确认同名 tmux 会话和日志不存在，并检查物理磁盘余量。本次七例都成功，串行累计
约 63 分 27 秒；完整指标、预算反事实和完整性检查见
`../reference/local-reuse-unbounded-full-run-2026-08-17.md`。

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

### 4.3 正文范围实验

2026-08-19 使用未清洗输入（`--preprocessing-profile none`），按第 4 节命令的 local-reuse 参数，只选择
`001-2`、`002-21`、`006-3`，使用
`--stream-scope prose --max-blocks 120000` 串行各运行一次。300 秒墙钟和默认结果字节预算均未关闭：

| 用例 | 结果 | stream building | alignment candidate | 说明 |
|---|---|---:|---:|---|
| `001-2` | 300 秒超时 | 0.52 秒 | 140,660 | 正文 alignment 仍未完成 |
| `002-21` | 300 秒超时 | 4.41 秒 | 51,401 | 表格映射热点消失，正文 alignment 仍未完成 |
| `006-3` | 11.65 秒完成 | 0.35 秒 | 545 | 88 个正文组，表格只保留为上下文 |

失败目录只含安全 `failure.json`，不得用关闭预算的补跑覆盖这次结论。完整工作量、`all` 兼容检查和 006
正文结果差异见 `../reference/local-reuse-prose-scope-2026-08-19.md`。

项目负责人随后明确要求只取消墙钟限制再跑一次。复现时沿用同一条 benchmark 命令，增加
`--no-timeout` 并更换未使用的 `--output-prefix`；不要同时增加 `--no-result-byte-limit`。补跑结果为：

| 用例 | 结果 | 总耗时 | 组 | 结果体积 |
|---|---|---:|---:|---:|
| `001-2` | 完成 | 548.75 秒 | 294 | 23,818,240 B |
| `002-21` | 结果预算失败 | 961.36 秒 | 4,882 | 122,929,152 / 104,857,600 B |
| `006-3` | 完成 | 10.92 秒 | 88 | 4,726,784 B |

`002-21` 已完成匹配、分组和验证，随后因默认结果预算失败，所以失败目录仍只有 `failure.json`。除非另有批准，
不要因为已经取消墙钟就顺手关闭结果字节预算。

### 4.4 融合算法真实实验

2026-08-19 使用未清洗输入（`--preprocessing-profile none`），按第 3.1 节算法参数，对
`001-2`、`002-21`、`006-3` 串行各运行一次默认预算。结果是：`001`
300 秒超时，`002` 超过默认 100,000 block 包络，`006` 在 11.66 秒内完成。

design `0014` 已批准只对默认失败用例另起诊断补跑。复现命令仍使用第 4 节 benchmark，只选择融合算法与
`001/002`，并增加：

```bash
--no-timeout --no-result-byte-limit --max-blocks 120000
```

不要关闭其他预算。该轮 `001`、`002` 分别在 626.14 和 1,020.49 秒完成；表格分支只用 3.03 和 19.58 秒，
正文分支仍用 611.52 和 941.34 秒。完整参数、分支计数、结果体积和安全检查见
`../reference/hybrid-table-prose-real-cases-2026-08-19.md`。

## 5. 失败判断

| 退出码 | 含义 |
|---:|---|
| `0` | 完整成功 |
| `2` | 输入、算法身份、目录或配置不合法 |
| `3` | 超出当前研究包络 |
| `4` | 时间、seed/candidate、边、临时空间或结果预算超限 |
| `5` | 算法、存储或内部一致性错误 |

默认结果预算同时应用 5 MiB 下限、输入字节数 7 倍动态值和 100 MiB 绝对上限。只有经 design 批准的
研究命令才使用 `--no-result-byte-limit`；成功 manifest 仍记录实际 `result_bytes`，且配置中
`max_result_bytes` 为 `null`。受控失败目录只应包含
`failure.json`；schema v3 中的 counts、sizes 和 component seconds 都是白名单匿名数值。若进程被系统强制
终止，确认进程已经退出后再检查对应算法目录内的点前缀 staging 和 `experiments/tmp/compare-*`，不要误删
已完成结果。
