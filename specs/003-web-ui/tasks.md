# Tasks: Web 出卷界面（003）

**Input**: 设计文档 `specs/003-web-ui/`（spec.md、plan.md）

**Prerequisites**: plan.md ✅、spec.md ✅

**Tests**: MANDATORY — 本仓库执行 Test-First（constitution 原则 I）。两个用户故事的第一组任务都是「写失败的测试」，
不得标为可选、不得跳过、不得后补。

**Organization**: US1 = M0 选范围 → 生成 → 下载 Word；US2 = M1 预览 / 缺题提示 / 历史列表。
Phase 1 = 测试先行（RED），Phase 2 = US1 实现，Phase 3 = US2 实现，Phase 4 = 验收。

## Phase 1：测试先行（RED）— MANDATORY

- [x] T001 [P] [US1] 写 US1 的失败测试，in `tests/test_web.py`
  - 产出：首页默认范围来自配比（改 `default_units` 跟着变）/ 示例卷 → 下载 `.docx`（python-docx 重开段落数 > 0）/
    真实数据期中 → 中文缺题页点名 T13/T14/T16 / 单元卷与坏学年 → 中文提示、无堆栈 / 固定按钮文案 / 禁用词。
  - 验证：`uv run pytest -q tests/test_web.py` → 全红，失败原因
    `ModuleNotFoundError: No module named 'teacher_tiku.web'`。
- [x] T002 [P] [US2] 写 US2 的失败测试，in `tests/test_web.py`
  - 产出：预览页 200 且含材料正文、拼音提示、作答区提示与「这里是内容预览，不含格线/分页；排版请以下载的 Word 为准」/
    `/paper/<id>/pdf` 与 `/paper/<id>/status` 返回 404 且 `web/app.py` 不再引用 pdf 模块/
    历史倒序 + 重新下载 / 未知编号中文 404 / `filename*=UTF-8''` 中文文件名 / 本地 HTMX 静态文件可访问。
    PDF 预览相关断言已移除（LSYE-47）：Web 只做文字预览 + 下载 Word，排版以 Word 打开为准。
- [x] T003 [P] [US1] 写页面硬规则的失败测试，in `tests/test_web.py`
  - 产出：五类页面（首页 / 预览 / 缺题 / 历史 / 404）不得出现 `Paper JSON`、`seed`、`draft`、`题库`、
    `profile`、`YAML`、`approved`、`rejected`、`pydantic`；不得出现本机绝对路径。
- [x] T004 [US1] 跑一次红测试并记录输出（贴 PR / issue）；红的原因必须是「界面层还没实现」。

> 没有这一步的 PR 视为未完成。

## Phase 2：实现 US1（GREEN）— M0 闭环

- [x] T005 [US1] `src/teacher_tiku/web/app.py`：`create_app()`、`GET /`（默认范围读 `paper-profiles.yaml`
  的 `default_units`）、`POST /paper`（成功存 `out/papers/<id>.json` 并跳预览；缺题渲染中文缺题页）、`POST /sample-paper`
- [x] T006 [US1] `GET /paper/<id>/docx`：按需渲染并缓存 `.docx`，`filename*=UTF-8''` 中文下载名
- [x] T007 [US1] `src/teacher_tiku/web/templates/`：`base.html`（内联 CSS）、`index.html`、`missing.html`、`error.html`
- [x] T008 [US1] `src/teacher_tiku/cli/main.py`：`web --host --port` 子命令（默认 `127.0.0.1:8000`）；`pyproject.toml` 加 `flask`
- [x] T009 [US1] 表单与范围校验全部中文：单元卷 / 非六年级 / 坏学年 / 六下无数据 → 中文解释 + 下一步，不 500
  - 覆盖（`tests/test_web.py`）：`test_unit_paper_is_rejected_with_chinese_explanation`、
    `test_grade_outside_v1_is_rejected_in_chinese`、`test_six_down_without_curriculum_shows_data_gap`、
    `test_missing_academic_year_is_required_not_silently_filled`、`test_bad_academic_year_is_explained_in_chinese`、
    `test_broken_profile_is_reported_in_chinese_without_output`、`test_sample_data_error_is_explained_in_chinese`。

## Phase 3：实现 US2（GREEN）— M1 预览与历史

- [x] T010 [US2] `src/teacher_tiku/web/pdf.py`：探测 `soffice`、`--headless --convert-to pdf`、超时/失败返回 False（PDF 预览已移除（LSYE-47）：Web 只做文字预览 + 下载 Word，排版以 Word 打开为准）
- [x] T011 [US2] `GET /paper/<id>`：同步返回文字版内容预览 + 「这里是内容预览，不含格线/分页；排版请以下载的 Word 为准」；
  PDF 预览与 `/paper/<id>/pdf`、`/paper/<id>/status` 路由已移除（LSYE-47）：Web 只做文字预览 + 下载 Word，排版以 Word 打开为准
- [x] T012 [US2] `GET /papers` 历史列表（时间倒序、可重新下载）；未知编号中文 404
- [x] T013 [US2] 本地 vendor `static/htmx.min.js`（不引 CDN），用于改卷型/册次时刷新默认范围（`GET /scope`）

## Phase 4：验收

- [x] T014 跑 `uv run pytest -q`（全绿）与 `uv run ruff check .`
- [x] T015 实测：`uv run teacher-tiku web --port 8765` → `curl /` 200；示例卷下载 `.docx` 并断言结构
- [x] T016 生成首页 / 预览页 / 缺题页自包含 HTML 快照，附到 issue；评论写清启动命令、端口、走过的页面、
  哪些是近似预览
- [ ] T017 人工：产品主人在评论里看过界面快照后确认合入；PR 停在 open 不自行合并

## Phase 6：视觉方向重定（第三轮，2026-12-14 产品主人转向 `frontend-design`）

- [x] T024 [P] `specs/003-web-ui/design.md` 重写：先出设计计划（色 / 字 / 版式 / 原则）→ 对照技能点名的
  默认长相自审（SaaS-card kit、奶油底+陶土色、中点串、按钮箭头等逐条否掉）→ 再写代码
- [x] T025 重写 `static/app.css`：纸白 `#FAFAF8` + 墨 `#17181A` + 唯一强调色印刷朱红 `#C0392B`；
  标题宋体、正文等线；1px 线分区、删掉所有卡片圆角/阴影；按钮 4px 直角；页面载入 200ms 淡入
- [x] T026 重写模板：田字格「语」字标记 + 两行宋体 H1 + 左窄栏步骤；印刷表单行；缺题页改
  「批改单」（左朱红竖线 + 右侧还差 N 道）；预览页左纸右 sticky 细线栏；历史页空态插画；去掉中点串
- [x] T027 更新视觉测试：token 断言改为新口径；新增「模板不得出现 `A · B · C` 中点串」；原 20 条保持不变
- [x] T028 重出 4 张自包含快照（首页浅色 / 首页暗色 / 缺题页 / 预览页），附到 issue

## Phase 7：视觉重做（第二轮，2026-12-14 产品主人反馈「界面太丑」）

- [x] T018 [P] `specs/003-web-ui/design.md`：design tokens（浅色 / 暗色）、组件约定、页面要点、硬约束
- [x] T019 新建单文件 `src/teacher_tiku/web/static/app.css`（≤700 行）：tokens、布局、按钮、表单、
  预览两栏 + sticky、缺题进度清单、历史空态、响应式、暗色 token、reduced-motion
- [x] T020 重写模板：细导航（≤56px）、三步 stepper、自绘 select chevron（内联 SVG）、预览右栏元信息、
  缺题进度条清单、历史空态插画；提示条补 `role="status"` / `aria-live="polite"`
- [x] T021 新增测试：模板无外部资源引用、`app.css` 存在且每页引用一次（≤700 行）、`label for` 关联、
  提示条可访问性；保留原 20 条断言
- [x] T022 [US2] 重出 4 张自包含快照（首页浅色 / 首页暗色 / 缺题页 / 预览页），内联 CSS，附到 issue
- [ ] T023 人工：产品主人确认视觉后合入 PR #21

## Phase 8：评审整改（LSYE-32）

- [x] T029 [P] 写整改的失败测试，in `tests/test_web.py`：学年默认值按当前日期推导、缺学年必填 /
  卷型与年级选项来自 `selection` 常量 / 渲染失败不留 JSON 与历史记录 / 下载 `.docx` 与直接渲染逐部件一致 /
  夹具题库走 `POST /paper → 303 → 预览 → 下载` / `SelectionDataGap`、`ScopeNotSupported`、`PaperAssemblyError`、
  `UnsupportedAnswerAreaError`、`SampleDataError` 各一条 / `web/` 不得 `import docx`、`lxml`
- [x] T030 `docs/adr/0003-本机Web界面.md`：为什么 v1 要本机界面、Flask + Jinja2 + HTMX 的取舍与依赖账、边界（只绑 127.0.0.1 / 无鉴权 / 不联网）、与 ADR 0001 的关系
- [x] T031 `web/app.py` 单主题：卷型/年级选项从 `selection.selector` 派生；学年不预填死年份（按日期推导、显示、可改、请求必须显式带上）；`_save_new_paper` 先渲染成功再落 JSON，失败删残留
- [x] T032 本机形态补强：`--host` 非回环启动告警；表单 POST 同源（`Origin`）校验；`static/README.md` 记录 htmx 版本/来源/许可证；缺题页题型编码标注「维护者编号」；并发预览只跑一个 PDF 转换（已移除（LSYE-47）：Web 只做文字预览 + 下载 Word，排版以 Word 打开为准）
- [x] T033 同步文档：`docs/需求基线.md` §4 / §7 / §10 / D3、`README.md` 形态行、`AGENTS.md`（`web/` 目录与硬规则 9、`web` 启动命令、版式改为 feature 004）、`spec.md` FR-002 + `plan.md` 依赖账与 Complexity Tracking

## Dependencies & Execution Order

- T001–T004（红）先做；T005 依赖 T004；T006/T007 依赖 T005；T008 依赖 T005；T009 与 T005 同批；
  T010 独立；T011/T012 依赖 T005 与 T010；T013 独立；T014–T017 最后；T029–T033 接在 T028 之后（评审整改）。

## Notes

- `[P]` = 不同文件、无依赖
- 范围仍是 V1：只支持六年级上/下册 × 期中/期末；范围外给中文解释，不静默套参数
- 删题/换题（M2）要 `selection` 新增「换一题」接口，不在本轮；答案版导出、部署同样不在本轮
- 预览是文字版内容预览，不含格线/分页；排版以 Word 打开为准（已移除（LSYE-47）：Web 只做文字预览 + 下载 Word，排版以 Word 打开为准），打印精度仍按 ADR 0001 §8.3 人工验收
