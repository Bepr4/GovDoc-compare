# 使用本地 compare 结果查看器

> **已验证：2026-08-14。更新触发点。** 前端安装、构建命令、查看器启动命令、端口、结果目录或页面能力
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
```

## 2. 启动查看器

在仓库根目录执行：

```bash
conda run --no-capture-output -n GovDoc-SaaS \
  python -m govdoc_compare.viewer \
  --data-root /home/lihaoze/gov_test_data/compare
```

`--data-root` 是可选项；也可设置 `GOVDOC_COMPARE_DATA_ROOT`。提供后，后端按 manifest SHA-256 只读匹配
`uploads/*.md`，页面显示真实 Markdown basename；不提供或匹配失败时显示 `d0001` 等匿名编号。前端本身
不知道 data root、摘要或文件系统结构。

终端会打印本机 URL，默认是 `http://127.0.0.1:8765`。浏览器打开后：

1. 依次选择运行日期、测试序号、版本和具体轮次；
2. 在结果页切换 `Exact` 或 `Similar`；
3. 使用长度、文档数和排序缩小清单；
4. 选择一组查看完整文本、证据距离和 occurrences；
5. 选择 occurrence 查看目标 source block 前后各两个原始块；
6. schema v2/v3 的表格项会标明“已提取第 N 行用于匹配”，v3 宽容恢复的表格另标“修复后提取”；页面把
   提取文本和原始表格 Markdown 分开显示。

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
| 显示“不支持的结果 schema” | 查看器只读 schema v1、v2 和 v3；不要修改数据库，先确认结果是否来自未知新版本 |
| 结果库不存在或无法读取 | 检查实验是否完整发布，不要从 staging、失败目录或外部路径打开 |
| 页面只有空类别 | 该类别可能确实没有组，先清除长度和文档数筛选 |
| 只显示 `d0001`，没有文件名 | 启动时未提供 data root，或当前文件摘要与当次 manifest 不一致；不要按排序猜测名称 |
| 上下文无法回到 PDF 页码 | 结果只保存 Markdown block 与 source spans，当前没有原件版面 provenance |

页面显示的是真实客户文本。不得截图、分享、复制到提交或导出浏览器数据；查看器本地只读不改变原有数据
安全边界。

## 4. 本轮验证记录

2026-08-14 使用 Node `v20.20.2`、npm `10.8.2` 和 `GovDoc-SaaS` conda 环境验证：

- 前端 7 项组件测试通过，生产构建通过；
- Python 常规测试 84 项通过；七个真实用例的 HTML 表格恢复 benchmark 各完成 1 次；
- 组件测试确认普通和修复表格均显示提取行、按父 source block 请求上下文、原始 HTML 以文本显示而不生成
  DOM 表格；
- 以 `001-2` 的历史 schema v1 和本轮 schema v2 成功结果启动生产服务；静态页、运行概要、exact 详情和
  上下文请求均返回 HTTP 200，并通过摘要匹配解析出 2/2 个真实 Markdown basename；
- v2 smoke 从一个真实 table-row exact occurrence 定位到父 HTML 表格 source block，并取得原始 Markdown；
- schema v3 的目录读取、查询路径和“修复后提取”展示由 Python 与前端组件测试覆盖；本轮未另做 v3 HTTP smoke；
- POST 返回 HTTP 405；smoke 前后两份 `result.sqlite3` 的 SHA-256 均一致，确认查看器未回写结果；
- 本轮未使用 GUI 浏览器做人工视觉回归；关键交互由组件测试覆盖，页面人眼观感仍应由使用者实际浏览结果时确认。
