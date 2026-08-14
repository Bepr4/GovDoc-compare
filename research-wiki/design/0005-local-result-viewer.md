# 0005：本地 compare 结果查看器

## 状态

已批准。2026-08-13，项目负责人确认按本文实现纯只读结果查看器；不增加人工标注、抽样和指标能力，
也不为未来结果格式预建 adapter 或插件系统。本文自此冻结，后续决策变化须新建设计并指向本文。

本文设计一个只服务于 GovDoc-compare 研究的本地只读界面，让研究者直接浏览 `experiments/results/` 中的
匹配结果，并凭人类观感检查代表文本、成员文本和上下文是否合理。

它不是人工标注系统，不保存判断、抽样队列或质量指标；也不是 GovDoc-SaaS 的产品前端。批准后才能创建
前端目录、引入依赖和开始实现。

## 1. 问题

旧语义兼容基线已经把完整结果写入 `result.sqlite3`。当前 `research/inspect_result.py` 只安全输出计数、
耗时和资源指标；`ResultReader` 虽提供分页和单组详情，但人仍需写临时代码才能看到文本。

因此实验完成后很难直接回答最朴素的问题：

- exact 结果在人眼看来是不是有意义的相同内容；
- similar 组的代表文本与每个成员是否真的近似；
- 错误是否主要来自短文本、OCR、表格或不合理分块；
- 同一内容在各匿名文档的哪个 block 出现，前后语境是什么。

本查看器解决“看不到结果”的问题。它只能帮助研究者形成直观判断和发现失败案例，不能把浏览感受自动
变成 precision/recall，也不能发现算法没有输出的漏匹配。

## 2. 旧 compare 前端提供的参考

只读参考：

- `GovDoc-Editor/frontend/src/pages/DocCompareResultPage.tsx`；
- `GovDoc-Editor/frontend/src/api/compare.ts`；
- `GovDoc-Editor/research-wiki/plans/compare-lazy-load.md`。

旧结果页有三个适合复用的交互思路：分类清单与计数、选择匹配后按需加载详情、在匿名文档上下文中定位
目标 block。以下旧产品能力不进入本项目：任务创建与历史、上传、重试、高亮副本下载、真实文件名和
“疑似抄袭”等业务表达。

不复制旧前端源码、组件或样式。旧界面绑定旧 match schema 和生产 API，本项目只参考其信息布局和按需
加载方式。

## 3. 目标与非目标

### 3.1 第一版目标

1. 自动列出 `experiments/results/` 下可读取的成功运行；
2. 展示匿名用例、运行时间、文档数、组数和算法配置等安全概要；
3. 分页、筛选和排序 exact / similar 组，不一次加载全部文本；
4. 查看一组完整文本、成员、代表证据边、距离、阈值和所有 occurrences；
5. 在 occurrence 所属匿名文档中展示目标 block 前后的有限上下文；
6. 对 similar 组固定代表文本，一次切换查看一个成员，避免多文档场景挤成十几列；
7. 整个过程只读，不修改结果、测试集或其他实验产物。

### 3.2 非目标

- 不记录“正确/错误”、备注、标签或浏览进度；
- 不设计抽样、标注指南、precision、recall 或验收门槛；
- 不发起 compare，不上传、转换、复制或删除文书；
- 不在页面中修改阈值并重跑算法；
- 不定位回原 PDF/DOCX 的页码、坐标和样式；
- 不做账号、租户、权限、远程访问、分享和部署；
- 不把本界面作为 GovDoc-SaaS 的产品契约或视觉方案。

## 4. 页面与交互

### 4.1 运行选择页

启动后扫描结果根目录的直接子目录。一个目录只有同时满足以下条件才可打开：

- 不是以点开头的 staging；
- 不是软链接；
- 包含 `manifest.json` 和 `result.sqlite3`；
- manifest 状态为 `completed`；
- SQLite schema version 为当前读取器支持的版本。

列表只展示目录 basename、匿名 `case_id`、`started_at`、文档数、exact/similar 组数、运行耗时、结果大小、
Git commit 短值和 dirty 状态。不得展示输入路径、文件名、文档摘要或环境绝对路径。

无法读取或 schema 不支持的目录显示中立错误状态，不因一个损坏结果阻止其他结果打开。失败产物不进入
匹配查看页。

### 4.2 结果总览

打开运行后显示以下中立统计：

- 文档数、occurrence 数；
- exact 组数、similar 组数、永久证据边数；
- 候选数、验真边数、墙钟时间和峰值 RSS；
- 当前阈值、最短 similar 长度和算法版本。

这些值分别来自只读结果库和 manifest，页面不重新定义指标，也不显示“雷同率”“串标风险”或“抄袭率”。

### 4.3 匹配浏览页

主界面采用左侧清单、右侧证据详情的双栏布局：

```text
┌──────────────────────────────────────────────────────────────────────┐
│ 运行选择 / case / 配置                              exact | similar │
├──────────────────────┬───────────────────────────────────────────────┤
│ 匹配清单             │ 证据详情                                      │
│                      │                                               │
│ 类别、长度、文档数   │ 代表文本                 当前成员文本          │
│ 排序、分页           │                                               │
│                      │ 距离 / 阈值、成员 2 / 5                        │
│ 文本预览             │ [上一个成员] [下一个成员]                     │
│ 匿名 group ID        │                                               │
│ 涉及文档与位置数     │ d0001 目标 block 和上下文 | d0003 目标与上下文 │
└──────────────────────┴───────────────────────────────────────────────┘
```

清单提供：

- `exact` / `similar` 类别切换及总数；
- 最小字符长度、最少涉及文档数筛选；
- group ID 精确跳转；
- 页大小 20、50、100；
- exact 可按默认顺序、长度升降序排序；
- similar 可按默认顺序、代表长度升降序、最大距离升降序排序；
- 所有排序以 group ID 作为最终 tie-breaker，翻页结果稳定。

不提供全文关键词搜索。它容易把客户文本放进 URL、访问日志或浏览器历史，且不是第一版查看匹配所必需。

### 4.4 exact 详情

exact 组只展示一份 canonical text，不伪造两份相同文本。下方按 `document_id` 分组列出所有 occurrences，
每项显示 block index 和 source spans。选择 occurrence 后加载该文档前后各两个 block；同一文本多次出现时
可逐个切换。

### 4.5 similar 详情

similar 组固定显示代表文本，右侧一次显示一个非代表成员。成员选择器同时展示：

- 成员序号和匿名 canonical string ID；
- 代表到该成员证据边的 Hamming distance 与 threshold；
- 两端各自的匿名文档和 occurrence 数。

规范结果保证每个非代表成员都有一条代表证据边。查看器若发现缺边、重复成员或无法关联 occurrence，显示
“结果不一致”并拒绝猜测关系。

两侧文本保留空白并独立滚动。第一版不额外计算字符 diff：当前算法证据是 SimHash 距离，临时引入另一套
对齐算法可能让视觉高亮被误解为规范证据。人可以直接对照完整文本，后续若确有需要再单独设计纯展示 diff。

### 4.6 occurrence 上下文

结果库已经保存每个文档的全部 occurrences、展示文本和 block index，因此上下文直接从同一个
`result.sqlite3` 查询，不读取真实测试集路径。

- 默认返回目标 block 前后各两个 block，允许范围为 0–5；
- 目标 block 有明确边框和编号，上下文仅作语境展示；
- source span 使用 Python Unicode code point 半开区间原值，不换算成浏览器 UTF-16 offset；
- 超长 block 折叠显示，用户明确展开后才传输完整文本；
- 页面不宣称这些 block 对应原 PDF 页码或视觉版面。

## 5. 架构与依赖

### 5.1 方案比较

| 方案 | 优点 | 主要问题 | 决定 |
|---|---|---|---|
| 生成静态 HTML 报告 | 实现简单 | 重复物化客户文本，大结果难分页，容易形成新的敏感产物 | 否决 |
| Streamlit | 原型快 | 长文本、多栏局部状态和精细分页受框架重跑模型限制 | 不采用 |
| 手写 HTML/CSS/JS | 依赖少 | 多成员、分页和上下文状态缺少类型与组件测试保护 | 不采用 |
| React + TypeScript + Vite，本地 Python 只读 API | 交互清晰，易测试，能借鉴旧页面 | 增加 Node 构建工具链 | 采用 |
| 复用旧 GovDoc-Editor 前端 | 初看较快 | 旧 schema、生产 API 和依赖面不适合独立研究仓库 | 否决 |

当前机器已验证 Node `v20.20.2`、npm `10.8.2`。前端固定 Node 20，采用 React、TypeScript、Vite 和
Vitest；使用原生 CSS，不引入 Tailwind、组件库、图标库、状态库或 React Router。提交
`package-lock.json`，忽略 `node_modules/` 和构建产物。

Python 服务只使用 3.11 标准库和当前 `govdoc_compare` 包，不引入 FastAPI、Flask 或数据库服务。它只提供
GET API 和前端静态资源，不能被 compare pipeline 反向导入。

### 5.2 数据流

```mermaid
flowchart LR
    A[experiments/results 只读扫描] --> B[viewer query service]
    C[result.sqlite3 mode=ro] --> B
    D[manifest.json 只读] --> B
    B --> E[127.0.0.1 GET API]
    E --> F[React 单页界面]
```

运行命令目标形态：

```bash
conda run -n GovDoc-SaaS python -m govdoc_compare.viewer \
  --results-root experiments/results
```

具体参数名可在实现时做不改变语义的机械调整；完成后以代码、测试和 guide 为准。开发时 Vite 代理
`/api` 到 Python 服务；正式查看前构建前端，由同一个 Python 进程提供静态文件与 API，只打开一个本机
URL。

## 6. 只读 API

第一版端点：

| 方法与路径 | 作用 |
|---|---|
| `GET /api/runs` | 有界分页列出可用运行与安全概要 |
| `GET /api/runs/{run_id}` | 单次运行的统计、配置和支持状态 |
| `GET /api/runs/{run_id}/groups` | category、筛选、排序和分页后的组摘要 |
| `GET /api/runs/{run_id}/groups/{category}/{group_id}` | 单组完整证据与 occurrence 摘要 |
| `GET /api/runs/{run_id}/context` | 指定 document/block 的有限上下文 |

约束：

- 只接受 GET、HEAD 和 OPTIONS；其他方法返回 405；
- run ID 只解析为结果根目录的直接子目录 basename，禁止斜杠、`..`、绝对路径和软链接；
- category、sort、page size、context radius 使用服务端白名单；
- 结果库使用 SQLite URI `mode=ro`，不执行 migration、PRAGMA 写入或临时表写入；
- 摘要接口最多返回 100 组，详情接口只返回一个组；
- 默认不记录访问路径、查询参数、响应体或文本内容；
- API 不返回输入路径、文件名、文档 SHA-256、环境路径和 Git 工作区文件清单。

## 7. 本地数据安全

- 服务固定绑定 `127.0.0.1` 或 `::1`，不提供公网绑定参数；
- 不开启 CORS，响应使用严格 CSP 和 `Cache-Control: no-store`；
- 前端不把文本写入 localStorage、IndexedDB、URL、浏览器通知或错误遥测；
- URL/hash 只允许出现匿名 run、group、document 和 block ID；
- 不生成新的文本报告、缓存数据库、截图或下载文件；
- 页面标明“本地敏感研究数据”，不提供分享、复制全部和批量导出；
- 打开真实结果前后比较 `result.sqlite3` SHA-256，真实 smoke 必须证明查看器没有回写。

浏览器页面必然显示当前选中的客户文本。操作者仍不得截图、同步或公开页面内容；查看器的本地只读限制不等于
获得传播数据的授权。

## 8. 实现文件与依赖顺序

批准后创建以下真实需要的文件，不预建空模块：

```text
src/govdoc_compare/viewer/
  __init__.py
  __main__.py
  catalog.py
  queries.py
  server.py
viewer-ui/
  package.json
  package-lock.json
  index.html
  tsconfig.json
  vite.config.ts
  src/{main,api,types,app,styles}.tsx/css
tests/viewer/
  test_catalog.py
  test_queries.py
  test_server.py
viewer-ui/src/*.test.tsx
```

实现顺序：

1. 结果目录安全扫描和只读查询；
2. 运行、分页清单、单组详情和上下文 GET API；
3. React 运行选择、总览和双栏查看页；
4. 合成结果的后端与前端测试；
5. 一个真实小用例的只读 smoke；
6. 更新 `.gitignore`、根 README、当前机制 explanation 和实际运行 guide。

若实现中发现标准库 HTTP 服务不足以可靠满足只读契约，应停止并新建设计比较轻量 Web 框架，不能静默
引入依赖。

## 9. 验收条件

### 9.1 机器验证

- 现有 Python 测试全部通过；
- 目录扫描拒绝越界路径、软链接、staging、失败结果和未知 schema；
- API 的筛选、稳定排序、分页上限、组详情、成员证据和上下文边界有合成测试；
- 非 GET 请求、非法 category/sort/radius、超范围页大小均被明确拒绝；
- 前端测试覆盖运行加载、类别切换、筛选、翻页、成员切换、occurrence 切换、空结果和读取失败；
- Node 20 下前端生产构建通过，依赖目录和构建产物未进入 Git；
- 服务器测试证明响应和默认日志不包含路径、文件名或非当前组的批量文本。

### 9.2 合成界面验收

合成数据至少覆盖：exact 多 occurrence、similar 二成员、similar 多成员、重复 occurrence、长文本、文档首尾
block、空类别和损坏证据关系。实际浏览器验证：

1. 从运行列表进入结果总览；
2. exact / similar 的计数、筛选、排序和分页正确；
3. similar 多成员逐一切换时，文本、距离、阈值和 occurrences 同步变化；
4. exact 只显示一份文本，并能切换不同文档位置；
5. 上下文不越过文档首尾，目标 block 清晰可见；
6. 刷新或返回后可以通过 URL 中的匿名 ID 恢复当前运行和 group，不包含客户文本。

### 9.3 真实结果 smoke

选择现有成功实验中的一个小用例，只读打开至少一个 exact 组和一个 similar 多成员组。运行前后计算
`result.sqlite3` SHA-256 并确认完全一致。只报告匿名 case ID、API/页面是否成功、组/边计数和未验证项；
不保存或提交原文、截图、浏览历史导出和客户可识别信息。

真实 smoke 证明的是查看器可以展示真实产物，不是算法质量通过。

## 10. 已知代价

- 增加 Node 20、npm lockfile和前端构建维护成本；
- 当前只看到 Markdown block 语境，无法恢复原文版面；
- 一次查看一个代表成员牺牲全组同时铺开的视觉总览，但能稳定支持最多 21 份文档；
- 不保存浏览进度，关闭页面后只依赖匿名 URL 恢复当前项；
- 不做字符 diff 时，长段落仍需人工滚动对照；
- 自由浏览只能发现可见误差，不能形成无偏质量结论或召回证据。
