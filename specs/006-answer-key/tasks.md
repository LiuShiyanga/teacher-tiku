# Tasks: 预览页显示答案 + 一次下载空白卷与答案两份 Word（006）

**Input**: `specs/006-answer-key/spec.md`、`plan.md`

**Prerequisites**: plan.md ✅、spec.md ✅

**Tests**: MANDATORY — constitution 原则 I。每个用户故事的第一组任务都是「写失败的测试」。
没有先失败测试的任务不算完成。

**Organization**: US1 = 预览页答案；US2 = 解析数据流与旧卷兼容；US3 = 两个 `.docx`、
一次点击下载、双缓存与 CLI。

## Phase 1：测试先行（RED）— MANDATORY

- [x] T001 [P] [US2] 写数据流失败测试：`build_paper` 每题带 `explanation` 且与题库一致；
  换题/删题保留解析；旧 Paper JSON（无 `explanation`）与样例卷仍加载；答案文件只出答案行。
  验证：`pytest -q tests/test_answer_key.py` → 红（缺 `explanation`/答案渲染）。
- [x] T002 [P] [US1] 写预览失败测试：期中卷与样例卷预览在对应位置显示各题型答案
  （选择题括号内字母+正确选项高亮、T2/T3 多空配对、T7/简答/阅读/习作答案块）、含答案提示、
  改卷/HTMX 后同步、无 `FORBIDDEN_TERMS`/绝对路径/外链/iframe/PDF、GET 预览不生成 docx；
  同步改造 `tests/test_web.py` 两处旧「预览不含答案」断言。验证：红（预览无答案）。
- [x] T003 [P] [US3] 写下载/答案文件/CLI 失败测试：空白卷无答案；独立答案文件标题/逐题
  答案+解析/题型覆盖/无卷面专属元素/确定性；两下载路由各自只返回自己文件与可读文件名；
  预览页/历史页含 `data-download-both`、两个 URL、两个单独下载回退链接与本地 JS；
  删题/换题后两份都更新且缓存不串；`--answer-key-out` 两态。验证：红（路由/模板/JS/开关缺失）。

> 没有这一步的 PR 视为未完成。

## Phase 2：US2 解析数据流（GREEN）

- [x] T004 [US2] `src/teacher_tiku/models/paper.py`：`Question.explanation: str = ""`（默认空串，
  `extra="forbid"`、`SCHEMA_VERSION = 1` 不变）
- [x] T005 [US2] `src/teacher_tiku/assembly/paper.py` 与 `assembly/editing.py` 带出
  `explanation=bank_question.explanation`

## Phase 3：US1 预览页显示答案（GREEN）

- [x] T006 [US1] `web/app.py::_preview_question`：`stem_display`（选择题括号填字母）、
  `correct_option`、`pinyin_pairs`（hints × blanks/答案按序配对）、`answer` 答案块；
  不读 docx、不触发渲染
- [x] T007 [US1] `templates/_paper_text.html`：题干用 `stem_display`、正确选项高亮、
  拼音配对答案、其余题 `.preview-answer` 答案块（空答案占位「（无答案）」）
- [x] T008 [US1] `templates/_preview_content.html`：新增提示「当前预览含答案；下载的空白试卷
  不含答案。」；`static/app.css` 增加答案块/标签/高亮/提示样式（沿用既有 token）

## Phase 4：US3 两个独立 `.docx`、一次点击两份、缓存与 CLI（GREEN）

- [x] T009 [US3] `render/docx.py`：新增纯函数 `render_answer_key`（标题/小标题/逐题答案与可选
  解析/页脚「答案 第 PAGE 页」/确定性保存，只用段落复用 `Layout` 既有参数）；`render_paper`
  保持只输出空白卷
- [x] T010 [US3] `web/app.py`：`_save_new_paper` 生成空白卷+答案两份并对齐 JSON mtime、失败全清；
  `_save_edited_paper` 删除两份缓存；`_ensure_docx`/`_ensure_answer_docx` 分开渲染；
  新增 `GET /paper/<id>/answer-docx`；两路由 UTF-8 文件名 `-空白试卷.docx` /
  `-参考答案与解析.docx`
- [x] T011 [US3] 模板与静态：`_preview_content.html`、`papers.html` 主下载入口带
  `data-download-both`/`data-blank-url`/`data-answer-url` 与两个可见单独下载链接；
  `base.html` 引用 `/static/download-both.js`；新增 `static/download-both.js` 实现一次点击
  依次触发两个 `.docx` 下载（无外链/CDN）
- [x] T012 [US3] `cli/main.py`：`render-paper` 新增 `--answer-key-out PATH`（默认不输出答案），
  同步 `--help` 与输出提示
- [x] T013 [US3] 文档：`docs/卷式规格.md` 更新 §8 规则 5 + 新增 §8.1 答案文件小节（不改既有
  数值）；`docs/adr/0001-技术选型.md` §6 规则 3 补兼容说明；`README.md` 当前状态与命令同步

## Phase 5：验收与交付

- [x] T014 全量 `uv run pytest -q` 绿；`uv run ruff check .`、`uv run ruff format --check .`
  （基线已有未格式化文件不属本单，如实说明）；`uv run teacher-tiku validate` 0 错 0 警；
  `uv run teacher-tiku check-docs` 过
- [x] T015 真实流程：`build-paper` 期中卷 → `render-paper --out 空白卷 --answer-key-out 答案文件`
  → python-docx 断言空白卷无答案、答案文件逐题与 JSON 一致；Web 生成→预览各题型答案可见→
  一键控件/两路由两份下载→删题/换题→预览答案与两份文件同步更新、缓存不串
- [x] T016 rebase 最新 `origin/main`，分两个 commit（`test: ...（红）`、`feat: ...（绿）`）force-push
  更新 PR #40（标题/描述改新口径，标题保留 LSYE-55），CI 绿后停在 open 等产品主人确认

## Dependencies & Execution Order

T001–T003（红）→ T004 → T005 → T006 → T007 → T008 → T009 → T010 → T011 → T012 → T013 →
T014 → T015 → T016。

## Notes

- 不改 `data/`（题库与样例卷）、`templates/paper-base.docx`、`render/layout.py` 既有默认值、
  既有 `specs/001–005`、既有配比语义与并行单测试；既有 `test_web.py` 两处预览答案断言按新
  口径改，其余安全/结构断言不放宽。
- 空白卷与答案文件是两个独立 `.docx`；不合并成一份、不以 zip 作为唯一入口。
- 旧 Paper JSON / 样例卷无解析时答案文件只省略解析行，不丢题。
