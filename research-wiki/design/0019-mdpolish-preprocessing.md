# 0019：mdpolish 清洗流程暂在 wheel-pilot 孵化

## 状态

已批准。2026-08-28，项目负责人决定暂不在 GovDoc-compare 中接入 `mdpolish`。GovDoc 文书所需的 Modifier、
profile、文件流程和评审先在 `/home/lihaoze/work/mdpolish-wheel-pilot` 中开发；规则成熟后，再回到本仓建立新的
实施设计并迁入正式 compare 流程。

本文取代评审期间尚未批准的“立即增加 mdpolish 依赖、运行时适配器和原文坐标投影”草案。旧草案没有生效，
本仓当前代码、CLI、manifest、结果 schema 和运行文档均不因此改变。本文自批准起冻结。

## 1. 为什么先放到 wheel-pilot

GovDoc 清洗还需要编写和反复调整多项 Modifier，`mdpolish` 本身也仍在迭代。wheel-pilot 已经承担正式 wheel
消费、项目规则、文件适配、清洗产物和本地评审，适合在规则尚未收敛时快速试验。

如果现在就把这些变化接进 GovDoc-compare，会让清洗规则迭代与对比算法研究互相干扰，也会过早冻结 profile、
失败语义和来源映射。暂时外置是开发阶段安排，不是最终跨仓运行契约。

## 2. 当前职责

| 对象 | 当前职责 |
|---|---|
| `mdpolish` | 提供通用 Modifier、Pipeline、精确编辑和评审能力 |
| `mdpolish-wheel-pilot` | 孵化 GovDoc 专用规则、组合顺序、文件流程和真实材料评审 |
| GovDoc-compare | 继续维护现有算法基线，盘点清洗边界，不提前接入未成熟流程 |

wheel-pilot 对真实材料的读取、产物目录、报告和数据安全，以它自己的设计与协作规则为准。本记录不授权
GovDoc-compare 修改 pilot、`mdpolish` 源码或 `/home/lihaoze/gov_test_data/compare/`。

## 3. 现有处理怎样看待

本项目当前名为“清洗”的逻辑并不都应该迁走：

| 处理类型 | 暂定归属 |
|---|---|
| OCR 断行、重复页眉、重复转义、转换残留等源 Markdown 修复 | 在 wheel-pilot 中作为 mdpolish Modifier 研究 |
| NBSP、零宽字符等源噪声 | 可以在 pilot 验证修复；compare 暂时保留规范化作为基线和防御 |
| 标题、列表、链接和强调标记到可比较文字的投影 | 保留在 compare |
| HTML / Markdown 表格识别、坏表恢复和按行提取 | 保留在 compare 的结构语义中 |
| 页码、纯符号、短文本排除和算法门槛 | 保留在 compare |

因此当前不删除 `clean_markdown_line()`、`normalize_text()` 或 `structured_text.py` 中的任何规则。规则在 pilot
中成熟，不自动证明 compare 内已有逻辑可以删除；迁移时仍要逐项做等价性和算法影响验证。

## 4. 什么时候回到本仓

至少满足以下条件后，才在 GovDoc-compare 新建设计实施迁移：

1. GovDoc profile 的 Modifier、版本、参数和顺序已经明确；
2. 使用固定正式 `mdpolish` 版本，合成测试和真实材料评审通过；
3. 清洗结果稳定，复跑不再产生修改，失败与不确定输入的处理已经确定；
4. 已明确哪些现有 compare 清理继续保留、哪些由 profile 覆盖、哪些可以删除；
5. 已决定 compare 如何调用清洗、记录版本，以及如何把匹配证据关联回进入清洗前的文书；
6. wheel-pilot 能提供迁移所需的规则代码、测试和匿名验证事实，不要求复制真实产物。

届时创建下一编号 design，并用 `supersedes: 0019-mdpolish-preprocessing` 记录正式接入方案。迁移的是成熟的
GovDoc profile、项目 Modifier 和调用流程，不复制 `mdpolish` 核心实现，也不把 wheel-pilot 变成长期运行依赖。

## 5. 当前非目标

- 不在本仓添加 `mdpolish` 依赖、adapter、profile 或新 CLI 参数；
- 不改变三套匹配算法、manifest、SQLite schema、查看器或 benchmark；
- 不提前规定成熟 profile 最终的模块、接口和坐标模型；
- 不把 wheel-pilot 的阶段性 cleaned/review 产物提交或复制进本仓；
- 不因清洗规则在 pilot 中可运行，就宣称它已经适合 GovDoc-compare 或 GovDoc-SaaS。
