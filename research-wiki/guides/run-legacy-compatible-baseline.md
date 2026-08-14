# 运行旧语义兼容研究基线

> **更新触发点。** CLI、安装方式、输出目录、benchmark 参数或结果检查命令改变时，必须同步重验并更新
> 本文。以下命令于 2026-08-13 在 `GovDoc-SaaS` conda 环境实际执行通过。

本指南只运行本仓库的研究代码。输入 Markdown 保持只读，结果写入被 Git 忽略的 `experiments/`；不要把
真实路径、文件名、manifest 或结果库复制进提交。

## 1. 准备环境

在仓库根目录把当前工作区以 editable 方式安装到既有环境，不下载依赖：

```bash
conda run -n GovDoc-SaaS python -m pip install --no-deps -e .
conda run -n GovDoc-SaaS python -m govdoc_compare --help
```

单元和合成集成测试：

```bash
conda run -n GovDoc-SaaS python -m pytest -q
```

没有设置真实测试集环境变量时，真实测试按设计显示为 skip，不是失败。

## 2. 运行一个任务

调用方显式把只读路径映射为匿名文档 ID：

```bash
conda run -n GovDoc-SaaS python -m govdoc_compare run \
  --case-id local-check \
  --input d0001=/read-only/path/a.md \
  --input d0002=/read-only/path/b.md \
  --output experiments/results/local-check
```

`output` 必须是尚不存在的 `experiments/results/` 子目录。成功后包含：

```text
result.sqlite3
manifest.json
summary.json
```

`manifest.json` 含输入内容摘要，整个结果目录属于敏感实验材料，不提交。`summary.json` 不含路径、文件名、
文本或逐文档摘要，但准备提交任何聚合材料前仍需人工检查。

## 3. 只读检查结果

检查器只打印计数、耗时、内存和字节数，不打印文本：

```bash
conda run -n GovDoc-SaaS python research/inspect_result.py \
  experiments/results/local-check
```

若要查看具体组，使用 Python 的 `ResultReader.fetch_group_page` 先取摘要，再用
`ResultReader.fetch_group_detail` 读取单组详情；不要批量打印真实文本到终端日志。

## 4. 运行真实 benchmark

真实用例预计超过一分钟，必须使用可观察 tmux。以下命令为每轮启动独立 Python 进程，避免后续轮次继承
前一轮的 `ru_maxrss` 历史峰值：

```bash
tmux new-session -s govdoc-compare-benchmark
conda run --no-capture-output -n GovDoc-SaaS python research/benchmark.py \
  --data-root /read-only/compare-root \
  --runs 3 \
  --output-prefix baseline
```

benchmark 每轮只打印匿名用例 ID、计数和资源指标。综合汇总写入 `experiments/results/`，仍属于忽略产物。

## 5. 失败怎样判断

退出码含义：

| 退出码 | 含义 |
|---:|---|
| `0` | 完整成功 |
| `2` | 输入或配置不合法 |
| `3` | 超出当前研究包络 |
| `4` | 时间、候选、边、内存或输出预算超限 |
| `5` | 算法、存储或内部一致性错误 |

受控失败目录只应包含 `failure.json`，不得含 `result.sqlite3`、WAL/SHM 或客户文本。若进程被不可捕获的
系统级强制终止，先检查 `experiments/results/` 中以点开头的 staging 和 `experiments/tmp/compare-*`；
确认对应进程已经退出后再按数据安全规则处理，不要误删已完成结果。
