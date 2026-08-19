# compare 结果版本与读取兼容性

> **更新触发点。** manifest、SQLite `user_version`、结果目录层级或查看器支持版本改变时，必须在同一变更中
> 更新本文；具体表和字段以 `storage.py`、viewer reader 与契约测试为权威。

本页只回答“一个结果由谁写、放在哪里、还能不能打开”，不复制维护 SQL 表定义或算法参数。

| 结果代际 | manifest | SQLite | 目录 | 当前写入 | 当前查看 |
|---|---:|---:|---|---|---|
| 历史基线 | v1 | v1 | `results/<run>/` | 否 | 是，legacy reader |
| 结构感知 / 表格来源 | v1 | v2 | `results/<run>/` | 否 | 是，legacy reader |
| HTML 表格局部恢复 | v1 | v3 | `results/<run>/` | 否 | 是，legacy reader |
| 两条独立算法 | v2 | v4 | `results/<algorithm>/<run>/` | 是 | 是，v4 reader |
| 表格/正文融合算法 | v2 | v5 | `results/hybrid-table-prose/<run>/` | 是 | 是，v5 reader |

v4 只允许父目录 `structured-simhash` 和 `local-reuse`，v5 只允许 `hybrid-table-prose`。目录算法、manifest
`algorithm.id` 和运行时选择必须一致；未知父目录、额外层级、软链接、manifest/SQLite 版本冲突和未知 v6
都拒绝。不能只修改 SQLite `user_version` 把 v4 冒充为 v5。

历史结果没有 `comparison_id`，可以单独查看但不能一键切算法。v4/v5 sibling 只有在匿名 comparison ID、case ID
和文档 SHA-256 集合同时一致时才关联。查看器不会按运行时间、run name 或输入文件名猜测。

v4/v5 的算法无关证据核心和 validator 不变量见 `../explanation/structure-aware-matching.md`。历史结果不迁移，
也不由本仓库回写。
