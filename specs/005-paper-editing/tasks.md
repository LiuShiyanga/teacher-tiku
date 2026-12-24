# Tasks: Web 改卷——手动删题 + 同知识点换一题（005）

**Input**: `specs/005-paper-editing/spec.md`、`plan.md`

**Prerequisites**: plan.md ✅、spec.md ✅

**Tests**: MANDATORY — constitution 原则 I。每个用户故事的第一组任务都是「写失败的测试」。
没有先失败测试的任务不算完成。

**Organization**: US1 = 删题，US2 = 同知识点换一题，US3 = 持久化/缓存/幂等/一致性。

## Phase 1：测试先行（RED）— MANDATORY

- [x] T001 [P] [US1] 写删题失败测试 `tests/test_paper_editing.py`：预览含「删除本题」入口、
  删中间题后题号连续且题量/总分正确、删除后材料只留被引用、删空大题（最后 1 题）中文拒绝且原卷不变、
  非法题号中文错误。验证：`pytest -q tests/test_paper_editing.py` → 红（路由 404 / 编辑模块未实现）。
- [x] T002 [P] [US2] 写换题失败测试：候选池硬条件（同范围/同型/同分/知识点交集/approved/排除已用与原题/
  材料形态一致）、换题原位替换与不变量、T16 无候选中文拒绝且原卷不变、阅读题跨材料换题维护 `materials`、
  新材料缺失拒绝、候选轮转。验证：红（replacement/editing 模块未实现）。
- [x] T003 [P] [US3] 写持久化与一致性失败测试：改后 JSON 与重新下载 `.docx` 题数一致（非旧缓存）、
  失败不写 JSON 不删 `.docx`、改卷不改 `seed` 且同 seed 重放原卷、跨源 403/非法 id 404 中文、
  改卷页面仍无 `FORBIDDEN_TERMS` 与本机绝对路径。验证：红。

> 没有这一步的 PR 视为未完成。

## Phase 2：US1 删题实现（GREEN）

- [x] T004 [US1] `src/teacher_tiku/selection/replacement.py`：`ReplacementUnavailable` + `locate_question`；
  `src/teacher_tiku/assembly/editing.py`：`PaperEditError` + `delete_question`（空大题拒绝、全卷重编号、
  `total_score` 重算、材料只留被引用、`seed` 不变）
- [x] T005 [US1] `web/app.py`：`POST /paper/<paper_id>/question/<int:number>/delete`（同源校验沿用、
  成功 303、失败 400 中文提示且原卷不变）；`templates/_paper_text.html` 加删题表单

## Phase 3：US2 换题实现（GREEN）

- [x] T006 [US2] `selection/replacement.py`：`replacement_candidates`（复用 `select` 闸门 + `assert_exportable`、
  范围单元解析、硬条件过滤）与 `choose_replacement`（确定性轮转；无候选中文原因）
- [x] T007 [US2] `assembly/editing.py`：`replace_question`（新题装配、原位替换、`materials` 维护与
  题库材料映射、无重复 `source_id`、`total_score` 不变）
- [x] T008 [US2] `web/app.py`：`POST /paper/<paper_id>/question/<int:number>/replace`；
  `templates/_paper_text.html` 加「换一题」表单；`templates/preview.html` 加成功/错误提示条

## Phase 4：US3 持久化、缓存与一致性

- [x] T009 [US3] `web/app.py`：`_save_edited_paper`（写 JSON 后失效 `.docx` 缓存）；`_ensure_docx` 缓存缺失或
  旧于 JSON 时重渲染；`_save_new_paper` 对齐 `.docx` mtime；历史页读改后 JSON
- [x] T010 [US3] 失败路径守卫：编辑异常不落盘、不删缓存；成功/错误文案不含内部术语与绝对路径

## Phase 5：验收与交付

- [x] T011 全量 `pytest -q` 绿、`ruff check .` 与 `ruff format --check .` 通过、`teacher-tiku validate` 0 错 0 警
- [x] T012 真实流程验证（test client）：期中卷预览 → 删题 → 换题 → 下载 `.docx` 题数一致 → T16 换题中文提示 → 页面硬规则
- [x] T013 `README.md` 同步「当前状态」提到预览页可删题/换题（只改必要一句）
- [x] T014 分两个 commit（`test: ...（红）`、`feat: ...（绿）`）推分支开 PR（标题带 LSYE-50，停在 open）

### 追加（交互优化）：改卷局部刷新 + 不跳回顶部

- [x] T015 先写失败测试：表单 HTMX 属性与滚动恢复脚本、HTMX 删题/换题返回局部片段（不整页、不 303）、
  HTMX 失败返回局部片段 + 中文错误且原卷不变、非 HTMX 保持 303 回退
- [x] T016 实现：拆 `templates/_preview_content.html` + `web/app.py` 的 `HX-Request` 片段分流 +
  固定提示浮层 `.edit-toast` + `preview.html` 的 `htmx:beforeSwap/afterSwap` 滚动位置保存/恢复
- [x] T017 全量 `pytest -q`、`ruff check .`、格式检查与 `teacher-tiku validate` 通过

### 追加（交互优化二）：提示框自动淡出 + 样式升级

- [x] T018 先写失败测试：无消息不显示浮层、成功/错误浮层 `data-dismiss-ms` 与 `toast-card` 样式类、
  页面脚本含 `is-leaving`/`setTimeout`、CSS 含卡片样式与进出场动画
- [x] T019 实现：`_preview_content.html` 提示卡结构 + `preview.html` 定时淡出脚本 + `app.css` 卡片样式/
  动画/reduced-motion
- [x] T020 全量 `pytest -q`、`ruff check .`、格式检查与 `teacher-tiku validate` 通过

### 追加（提示框配色）：成功绿色 / 失败红色

- [x] T021 先写失败测试：CSS 需含 `--success`（浅色/暗色）、成功卡片侧边与图标用 `--success`、失败用 `--vermilion`
- [x] T022 实现：`app.css` 新增 `--success` token 并区分 `.toast-card.is-success` / `.is-error` 的强调线与图标颜色
- [x] T023 全量 `pytest -q`、`ruff check .`、格式检查与 `teacher-tiku validate` 通过

## Dependencies & Execution Order

T001–T003（红）→ T004 → T005 → T006 → T007 → T008 → T009 → T010 → T011 → T012 → T013 → T014；
追加 T015（红）→ T016 → T017；追加二 T018（红）→ T019 → T020；追加三 T021（红）→ T022 → T023。

## Notes

- 不改 `data/`、`render/`、`templates/paper-base.docx`、`specs/001–004`、既有配比语义与 `test_web.py` 断言。
- 空大题口径：拒绝删除大题最后 1 道题（中文提示、原卷不变），因此不删大题、不重排大题序号。
- 换题需要跨材料时维护 `PaperSection.materials`（只留被引用、题库映射、去重、不悬空）。
