# Feature Specification: Web 出卷界面（M0 + M1）

**Feature Branch**: `003-web-ui`

**Created**: 2026-12-14

**Status**: Draft（本 issue = 实现 + 验收；M2 删题/换题与 M3 部署不在本轮）

**Input**: LSYE-31：「给老师用的 Web 界面第一步：不敲命令、不装 Python，浏览器里选范围 → 生成 → 下载 Word。」

## User Scenarios & Testing *(mandatory)*

### User Story 1 - 浏览器里选范围，点一下生成，下载 Word（M0，Priority: P1）

老师打开首页，选年级册次、卷型、学年，范围按配比文件自动填好；点「生成试卷」，成功就跳到预览页并拿到「下载 Word 试卷」；题量不足就给一张中文缺题清单，说清哪类题还差几道，不抛堆栈、不生成残缺卷。

**Why this priority**: 这是「老师不再碰命令行」的唯一闭环；没有它，其余界面都只是展示。

**Independent Test**: 用固定样例卷（数据现状下唯一能出完整卷的路径）走完 `POST /sample-paper → 预览 → GET /paper/<id>/docx`，下载物能用 python-docx 重新打开且段落数 > 0；用真实数据提交期中卷，看到点名 T13/T14/T16 的中文缺题页。

**Acceptance Scenarios**:

1. **Given** 首页，**When** 选「六年级上 / 期中 / 2025-2026」，**Then** 范围默认值是 `1,2,3,4`，且该默认值来自 `data/config/paper-profiles.yaml` 的 `default_units`（改配比，页面默认值跟着变）。
2. **Given** 首页表单，**When** 点「示例卷」并下载 Word，**Then** 得到 `.docx`，`Content-Disposition` 带 `filename*=UTF-8''…`，文件名是中文试卷名，下载物段落数 > 0。
3. **Given** 真实数据，**When** 提交六上期中，**Then** 200 + 中文缺题页，逐条点名缺的题型（含 T13 课内阅读 / T14 课外阅读 / T16 习作）与还差几道，并给出下一步（补题或改范围）。
4. **Given** 卷型选了单元卷（V1 范围外），**When** 提交，**Then** 中文解释「当前只支持期中、期末」并回到表单，不出现英文异常或堆栈。
5. **Given** 首页，**When** 打开表单，**Then** 学年默认值按当前日期推导（9 月开学口径）并显示出来、可以改；**When** 提交时学年为空或写错，**Then** 中文提示学年要写成 `2025-2026`，不生成卷子——服务端不静默套用任何年份。

### User Story 2 - 生成后先在页面看卷面，缺题/降级说清楚，历史卷子可重下（M1，Priority: P1）

老师生成后先看文字版内容预览：页面直接显示题目清单（含阅读材料正文、拼音提示与作答区提示），顶部明确提示「这里是内容预览，不含格线/分页；排版请以下载的 Word 为准」；缺题以中文清单呈现；历史页按时间倒序列出已生成的卷子，可重新下载。PDF 预览已移除（LSYE-47）：Web 只做文字预览 + 下载 Word，排版以 Word 打开为准。

**Independent Test**: 打开预览页验证 200 且含材料正文、拼音提示、作答区提示与提示语；`/paper/<id>/pdf` 与 `/paper/<id>/status` 返回 404；连生成两份，历史页新的在前且都能下载。

**Acceptance Scenarios**:

1. **Given** 已生成一份卷，**When** 打开预览页，**Then** 页面有「下载 Word 试卷」与文字版内容预览，并显示「这里是内容预览，不含格线/分页；排版请以下载的 Word 为准」。
2. **Given** 预览页，**When** 访问 `/paper/<id>/pdf` 或 `/paper/<id>/status`，**Then** 返回 404（PDF 预览已移除，LSYE-47：Web 只做文字预览 + 下载 Word，排版以 Word 打开为准）。
3. **Given** 已生成两份卷，**When** 打开历史页，**Then** 按生成时间倒序，每份都能重新下载。
4. **Given** 一个不存在的试卷编号，**When** 访问预览，**Then** 中文 404 页并给返回首页的入口。

### Edge Cases

- 题量不足（真实数据下期中必然发生）→ 列出全部缺题条目后停下，不静默减分、不生成半张卷。
- 六下 / 单元卷 / 非六年级 → 中文说明「当前只支持六年级上册/下册的期中、期末」，不套用别的参数。
- PDF 预览已移除（LSYE-47）：Web 只做文字预览 + 下载 Word，排版以 Word 打开为准；预览同步返回，不再有转换超时/失败/轮询。
- 文件名里有中文 → 下载名不乱码（RFC 5987 `filename*=UTF-8''`）。
- 页面 HTML 不得出现内部术语：`Paper JSON`、`seed`、`draft`、`题库`、`profile`、`YAML`、`approved`、`rejected`、`pydantic`。

## Requirements *(mandatory)*

- **FR-001**: 新增 `src/teacher_tiku/web/app.py` 的 `create_app()`；Flask + Jinja2 服务端渲染，单进程，不引前端构建链。
- **FR-002**: 路由 `GET /`（表单，范围默认值读配比文件的 `default_units`）、`GET /scope`（HTMX 片段：改卷型/册次时只刷新「范围」默认值）、`POST /paper`（组卷成功跳预览 / 缺题渲染中文缺题页）、`GET /paper/<id>`（文字版内容预览，同步返回）、`GET /paper/<id>/docx`（下载）、`GET /papers`（历史倒序）、`POST /sample-paper`（固定样例卷，数据不全时也能点通）；`GET /paper/<id>/pdf` 与 `GET /paper/<id>/status` 已移除（LSYE-47：Web 只做文字预览 + 下载 Word，排版以 Word 打开为准），访问返回 404。
- **FR-003**: 组卷与渲染**只调用**现有 `selection` / `assembly` / `render`；界面层不重写渲染、不复制第二套卷面逻辑；`render/` 与 `data/` 零改动。
- **FR-004**: 试卷编号为「时间戳 + 短随机」（如 `20261214-1030-a1b2`）；产物落 `out/papers/<id>.json|.docx`（`.docx` 为可重建缓存）。
- **FR-005**: 预览是文字版内容预览：只读 `paper.json` 同步渲染（含阅读材料正文、T2/T3 拼音提示、作答区提示），不依赖 LibreOffice / soffice；页面顶部显著提示「这里是内容预览，不含格线/分页；排版请以下载的 Word 为准」。PDF 预览已移除（LSYE-47）：Web 只做文字预览 + 下载 Word，排版以 Word 打开为准。
- **FR-006**: 所有错误信息为中文并说清下一步；页面 HTML 不得出现「文案硬规则」里的内部术语，也不得出现本机绝对路径。
- **FR-007**: 按钮文案固定为 `生成试卷`、`下载 Word 试卷`、`返回修改`。
- **FR-008**: 下载响应带 `Content-Disposition: attachment; filename*=UTF-8''…`，中文文件名不乱码。
- **FR-009**: HTMX 以**本地静态文件**内置（`src/teacher_tiku/web/static/htmx.min.js`），不得用 CDN、不引 npm；核心流程不依赖 JS 也能走通。
- **FR-010**: CLI 新增 `teacher-tiku web --host 127.0.0.1 --port 8000`；默认只绑本机。
- **FR-011**: 新增运行依赖只有 `flask`；数据文件、`render/`、`.specify/`、既有 specs 不动。

## Key Entities

- **Paper 产物**：`out/papers/<id>.json`（既有 `Paper` 结构）+ 同名 `.docx` 缓存（PDF 预览已移除（LSYE-47）：Web 只做文字预览 + 下载 Word，排版以 Word 打开为准）。
- **Paper id**：`YYYYMMDD-HHMM-<4 hex>`，同时是 URL 段与文件名前缀。
- **缺题条目**：复用 `assembly.paper.QuestionGap`（部分 / 题型 / 缺几题 / 每题分值），界面只做中文呈现。

## Success Criteria *(mandatory)*

- **SC-001**: `uv run pytest -q` 全绿；`tests/test_web.py` 有「先红后绿」记录（红 = 模块未实现）。
- **SC-002**: `uv run ruff check .` 通过。
- **SC-003**: `uv run teacher-tiku web --port 8765` 起服务，`curl /` 返回 200（或沙箱禁止常驻进程时，用 Flask test client + 一次性 curl 验证并说明）。
- **SC-004**: 示例卷路径下载到的 `.docx` 用 python-docx 打开，段落数 > 0；页面快照（首页 / 预览页 / 缺题页）附到 issue，供产品主人直接看。

## Assumptions & Out of Scope

- 本轮不做：删题/换题（M2，需 `selection` 提供换一题接口）、部署与口令（M3）、答案版导出、手机适配、账号体系。
- 六下暂无教材目录与题，选了给中文数据缺口提示，不是本轮缺陷。
- 预览是文字版内容预览，不含格线/分页；PDF 预览已移除（LSYE-47）：Web 只做文字预览 + 下载 Word，排版以 Word 打开为准；打印精度仍以 Word/WPS 打开与实纸验收为准（constitution 原则 II）。
- 只读 `data/`：不为演示去改审核状态或配比（LSYE-29 / LSYE-30 的范围）。
