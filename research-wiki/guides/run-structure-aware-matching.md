# 运行结构感知匹配候选

> **已验证：2026-08-14。更新触发点。** CLI、安装方式、输出目录、benchmark 参数、预算或结果检查命令
> 改变时，必须同步重验并更新本文。

本指南只运行本仓库研究代码。输入 Markdown 保持只读，结果写入被 Git 忽略的 `experiments/`；不要提交
真实路径、文件名、manifest 或结果库。

## 1. 准备和测试

```bash
conda run -n GovDoc-SaaS python -m pip install --no-deps -e .
conda run -n GovDoc-SaaS python -m govdoc_compare --help
conda run -n GovDoc-SaaS python -m pytest -q
```

未设置 `GOVDOC_COMPARE_DATA_ROOT` 时，真实数据测试显示为 skip，不是失败。

## 2. 运行一个任务

```bash
conda run -n GovDoc-SaaS python -m govdoc_compare run \
  --case-id local-check \
  --input d0001=/read-only/path/a.md \
  --input d0002=/read-only/path/b.md \
  --output experiments/results/local-check
```

输出目录必须尚不存在且位于 `experiments/results/`。成功目录含 `result.sqlite3`、`manifest.json` 和
`summary.json`。manifest 含输入摘要，整个目录仍是敏感实验材料。

安全检查只打印计数和资源指标：

```bash
conda run -n GovDoc-SaaS python research/inspect_result.py \
  experiments/results/local-check
```

## 3. 七个真实用例各跑一次

批量运行预计超过一分钟，放入可观察 tmux：

```bash
tmux new-session -s govdoc-structured-v1
conda run --no-capture-output -n GovDoc-SaaS python research/benchmark.py \
  --data-root /read-only/compare-root \
  --runs 1 \
  --output-prefix structured-final-v1
```

benchmark 每个任务使用独立 Python 进程，只打印匿名用例、计数和资源指标。汇总写入
`experiments/results/`。单轮耗时不得表述为均值或稳定性能结论。

## 4. 失败判断

| 退出码 | 含义 |
|---:|---|
| `0` | 完整成功 |
| `2` | 输入或配置不合法 |
| `3` | 超出当前研究包络 |
| `4` | 时间、候选、边、临时空间或结果预算超限 |
| `5` | 算法、存储或内部一致性错误 |

结果预算同时应用 5 MiB 下限、输入字节数 7 倍动态值和 100 MiB 绝对上限。受控失败目录只应包含
`failure.json`。若进程被系统强制终止，确认进程已经退出后再检查点前缀 staging 和
`experiments/tmp/compare-*`，不要误删已完成结果。
