# 使用本地 compare 结果查看器

> **已验证：2026-08-30。更新触发点。** 前端安装、构建命令、查看器启动命令、端口、结果目录或页面能力
> 改变时，必须同步重验并更新本文。

查看器用于直接浏览已经完成的研究结果。它只监听本机，只读取 `experiments/results/` 中的
`manifest.json` 和 `result.sqlite3`，不保存人工判断，也不修改实验产物。

## 1. 安装和验证前端

需要 Node 20。首次使用或 lockfile 改变后执行：

```bash
cd viewer-ui
npm ci
npm run test
npm run build
cd ..
```

`npm run build` 生成被 Git 忽略的 `viewer-ui/dist/`。不要提交 `node_modules/` 或 `dist/`。

Python 检查仍通过项目 conda 环境运行：

```bash
conda run -n GovDoc-SaaS python -m pytest -q
conda run -n GovDoc-SaaS python research/smoke_historical_results.py
```

第二条命令只读打开现有成功结果的计数、首个 exact/similar 详情和上下文，并比较每份 manifest/SQLite
查看前后的 SHA-256；它只打印版本汇总，不打印结果文本或运行名称。

## 2. 启动查看器

在仓库根目录执行：

```bash
conda run --no-capture-output -n GovDoc-SaaS \
  python -m govdoc_compare.viewer \
  --data-root /home/lihaoze/gov_test_data/compare
```

`--data-root` 是可选项；也可设置 `GOVDOC_COMPARE_DATA_ROOT`。提供后，后端按 manifest SHA-256 只读匹配
`uploads/*.md`（schema v6 使用原文摘要），页面显示真实 Markdown basename；不提供或匹配失败时显示 `d0001` 等匿名编号。前端本身
不知道 data root、摘要或文件系统结构。

终端会打印本机 URL，默认是 `http://127.0.0.1:8765`。浏览器打开后：

1. 依次选择运行日期、测试序号、算法、版本和具体轮次；
2. 当前 schema v4 `structured-simhash` 默认进入“连续片段”：先选择左右两份文档，再切换 `Exact 片段` 或
   `Similar 片段`；外框中的每一行仍对应一个原始 group；
3. Similar 外框出现多条“直接证据轨道”时，用“证据 1 / 证据 2”切换；两侧文本、逐行 Hamming distance、
   重复位置和上下文会一起更新；
4. 使用“查看原始逐行组”可回到未归并清单；其他算法和历史 schema 直接使用逐组视图；
5. 使用长度、文档数和排序缩小清单；片段视图已经固定文档对，因此没有“最少文档”筛选；
6. 选择一组查看完整文本、证据 metric 和 occurrences；局部复用结果直接按规范 alignment ops 高亮；
7. 选择 occurrence 查看所有相交 source blocks 及其前后原始块；
8. schema v2/v3 的表格项会标明“已提取第 N 行用于匹配”，v3 宽容恢复的表格另标“修复后提取”；页面把
   提取文本和原始表格 Markdown 分开显示；
9. schema v5 融合结果用“表格 SimHash”或“正文局部复用”标明组来源，分别显示 Hamming / edit ratio，
   并把表格 candidate pair 与正文 alignment candidate 分开统计；
10. schema v6 在运行概要显示 `govdoc-v1` 和 bundle identity，位置显示“清洗后区间 → 原文区间”；一个清洗后
    区间可能对应多个原文区间，不会伪装成一段连续原文。

按 `Ctrl+C` 停止服务。查看器不会自动打开浏览器，也不提供公网绑定、上传、下载或写入接口。

如果命令运行在远程服务器，浏览器不能直接访问服务器的 `127.0.0.1`。保持服务运行，并在本机另开终端建立
SSH 转发：

```bash
ssh -N -L 8765:127.0.0.1:8765 lihaoze@4090-server
```

然后在本机打开 `http://127.0.0.1:8765`。不要为了省略转发而把服务改成监听 `0.0.0.0`。

## 3. 看不到结果时怎样判断

| 现象 | 原因与处理 |
|---|---|
| 运行未出现在列表 | 只列出含成功 manifest 的非 staging 目录；先用基线检查器核对运行状态 |
| 显示“不支持的结果 schema” | 查看器只读 schema v1-v6；不要修改数据库，先确认结果是否来自未知新版本 |
| 没有“算法结果”切换框 | 历史结果没有 comparison ID，或另一运行的 comparison/case/文档摘要/preprocessing profile/bundle identity 不完全一致；查看器不会猜 sibling |
| 结果库不存在或无法读取 | 检查实验是否完整发布，不要从 staging、失败目录或外部路径打开 |
| 页面只有空类别 | 该类别可能确实没有组，先清除长度和文档数筛选 |
| Similar 片段数仍多于预期 | 外框只归并完全相同的有序 group 序列；顺序、类型或序列边界不同仍分框。多套 direct edge 应显示为框内轨道 |
| 首次打开很深的重复位置页需要数秒 | 位置乘积不会常驻内存，但深页首次仍需扫描到目标 offset；相同页会命中当前文档对缓存，切换文档对后缓存释放 |
| 只显示 `d0001`，没有文件名 | 启动时未提供 data root，或当前文件摘要与当次 manifest 不一致；不要按排序猜测名称 |
| 上下文无法回到 PDF 页码 | 结果只保存 Markdown block 与 source spans，当前没有原件版面 provenance |

页面显示的是真实客户文本。不得截图、分享、复制到提交或导出浏览器数据；查看器本地只读不改变原有数据
安全边界。

## 4. 本轮验证记录

2026-08-16 首次使用 Node 20、npm 和 `GovDoc-SaaS` conda 环境验证；2026-08-19 增加 schema v5 后重新运行
前端测试和生产构建；2026-08-30 增加 schema v6 后再次验证：

- 前端组件测试和生产构建通过；Python 常规测试通过，未配置真实数据环境变量时相关测试明确 skip；
- 组件测试确认普通和修复表格均显示提取行、按父 source block 请求上下文、原始 HTML 以文本显示而不生成
  DOM 表格；
- 以 `001-2` 的历史 schema v1 和本轮 schema v2 成功结果启动生产服务；静态页、运行概要、exact 详情和
  上下文请求均返回 HTTP 200，并通过摘要匹配解析出 2/2 个真实 Markdown basename；
- v2 smoke 从一个真实 table-row exact occurrence 定位到父 HTML 表格 source block，并取得原始 Markdown；
- legacy v1-v3、v4 与 v5 使用显式读取分支；合成测试覆盖三种算法目录、严格 sibling 关联、跨块上下文、
  direction-aware metric 和 alignment diff；
- v5 组件测试确认融合算法名称、两类组来源、两套阈值、两个最短长度和两类候选计数不会被压成共同分数；
- v6 合成测试覆盖 preprocessing provenance、清洗后/原文双坐标和缺表拒绝；真实 `006-3` 的三种算法结果
  均为 schema v6，查看器按同一 bundle 识别出 3 个 sibling；
- schema v4 片段合成与 API 测试确认同一有序 group 序列的两套 Similar direct edge 只产生一个外框、两条轨道，
  前端组件测试确认轨道切换会同步替换两侧逐行文本、距离和位置；
- 对 `004-2` 的一个已完成真实结果做只读复核：Exact 的 923 条原子关系形成 192 个外框，Similar 的 181 条
  原子关系形成 104 个外框和 130 条轨道；展开后三层关系无丢失、无重复，SQLite SHA-256 前后相同。103 个
  外框的初步估算忽略了一个 `prose`/`mixed` 类型边界，不能作为实现口径；
- 惰性位置派生对 537 个旧实现可计算的真实文档对类别逐页比较列表与详情 JSON，结果全部一致；七个结果库摘要
  均不变。`001-2` Exact 的 5,500,467 个关系格现形成 1,836 个外框，冷构建 8.382 秒、峰值 RSS
  54,169,600 B；location 最多轨道的最后一页首次请求 5.963 秒，相同页缓存命中后 0.000089 秒；
- POST 返回 HTTP 405；最新兼容 smoke 只读检查了 114 份可用结果（schema v1 50 份、v2 19 份、v3 8 份、
  v4 34 份、v5 3 份），查询错误和摘要变化均为 0；
- 本轮未使用 GUI 浏览器做人工视觉回归，也没有用三套算法重新跑全部七个真实用例；这些未验证项不能由
  组件测试或本轮 `001/002/006` 融合实验替代。
