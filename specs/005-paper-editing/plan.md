# Implementation Plan: Web 改卷（005）

**Branch**: `feat/005-paper-editing` | **Date**: 2026-12-24 | **Spec**: [spec.md](./spec.md)

## Summary

新增两个纯逻辑层：`selection/replacement.py` 负责「同知识点换一题」的候选筛选与确定性选取；
`assembly/editing.py` 负责删题重排、换题装配与阅读材料维护。`web/app.py` 只加两个表单 POST
路由与持久化/缓存失效，模板加按钮。删题不删空大题（拒绝删最后 1 题），改卷不碰 `seed`、
`build_paper`、`render/` 与 `data/`。

## 技术决定

1. **selection 层：`src/teacher_tiku/selection/replacement.py`**
   - `class ReplacementUnavailable(RuntimeError)`：中文原因（给老师看）。
   - `locate_question(paper: Paper, number: int) -> tuple[PaperSection, Question]`：按全卷连续题号定位，找不到抛 `ReplacementUnavailable`。
   - `replacement_candidates(repo: Repository, *, paper: Paper, question_number: int) -> list[BankQuestion]`：
     取当前小题的 `source_id` 记录（缺失/示例卷/题库无记录抛中文原因）；从 `paper.unit` 解析范围单元
     （`全册` 不限单元）；对每个单元调用既有 `selection.selector.select(...)`（复用 V1 与 approved 闸门，
     不直接读 YAML），再按「同 `type_code`、同 `score`、知识点交集非空、材料形态一致、排除卷内已用
     `source_id` 与原题」过滤；返回按 id 升序；对返回集调用 `assert_exportable` 兜底。
   - `choose_replacement(...) -> BankQuestion`：候选为空抛中文 `ReplacementUnavailable`；否则按 id 排序取
     第一个 `id > 当前题 id` 的候选，没有则取第一个（轮转，避免两题来回跳）。
   - 不复制 `build_paper`；不改 `selector.py` 既有语义。

2. **assembly 层：`src/teacher_tiku/assembly/editing.py`**（不改 `assembly/paper.py` 既有配比语义）
   - `class PaperEditError(RuntimeError)`：中文原因（删题/装配/材料缺失）。
   - `delete_question(paper: Paper, number: int) -> Paper`：定位（找不到报中文）；若所在大题只剩 1 题
     抛「这是『标题』大题的最后一道题，至少保留 1 道题，不能删除」；否则删题、全卷连续重编号、
     重建该部分 `materials`（只留仍被引用、首次引用顺序）、`total_score = round(sum, 2)`；
     其余字段（含 `seed`）原样保留并通过 `Paper.model_validate` 校验。
   - `replace_question(repo: Repository, paper: Paper, number: int) -> Paper`：调用 `choose_replacement`
     取新题；按题型表取 `name`/`answer_area` 构造 `PaperQuestion`（占原位置）；维护 `materials`
     （原有仍被引用的保留；新材料从 `repo.materials` 映射 `PaperMaterial(id,title,body)`，缺失报错；
     按首次引用顺序、去重）；重算 `total_score`；校验全卷无重复 `source_id` 后经 `Paper.model_validate` 返回。
   - 错误类型映射：`ReplacementUnavailable` 由 web 捕获为中文 400；assembly 内部材料/题型缺失抛 `PaperEditError`。

3. **Web 层：`src/teacher_tiku/web/app.py` + `templates/`**
   - 路由：`POST /paper/<paper_id>/question/<int:number>/delete`、
     `POST /paper/<paper_id>/question/<int:number>/replace`；沿用 `_reject_cross_origin_post` 与 `_load_paper`。
   - 成功：`write_paper_json` 写回 JSON → 删除 `<id>.docx` 缓存 → `303 /paper/<id>?notice=deleted|replaced&number=N`；
     预览页显示中文提示。
   - 失败（题号不存在、删最后 1 题、候选不足、材料/题型缺失）：不写 JSON、不删 `.docx`，返回 400，
     用预览模板 + 中文错误条（`role="status"`）显示原因，原卷不变。
   - `_save_new_paper` 在写完 JSON 后把 `.docx` 的 mtime 对齐 JSON（保持「先渲染后落 JSON」不留幽灵记录）；
     `_ensure_docx` 在 `.docx` 不存在或 mtime 旧于 JSON 时重新渲染；`_save_edited_paper` 显式删除旧 `.docx`。
   - 模板：`_paper_text.html` 每题加「换一题」「删除本题」两个 POST 表单（`paper_id` 由预览上下文传入）；
     `preview.html` 增加成功提示与错误提示区域（沿用 `.notice`）。纯服务端表单，不引新依赖/CDN。
   - 错误文案避用 `FORBIDDEN_TERMS`（如说「可用题目」而非内部术语），不含绝对路径。

4. **不改**：`data/`、`render/`、`templates/paper-base.docx`、`specs/001–004`、既有配比语义与测试断言；
   不新增依赖；`.gitignore` 已忽略 `.venv/`、`out/`。

5. **交互优化（LSYE-50 追加，不新增依赖）**：
   - 预览页拆出局部模板 `templates/_preview_content.html`（根节点 `#preview-content`：提示浮层 + 题目区 +
     侧栏元信息）；`preview.html` 只负责整页外壳与滚动位置保持脚本。
   - `_paper_text.html` 的「换一题」「删除本题」表单在普通 POST `action` 之外加 `hx-post` /
     `hx-target="#preview-content"` / `hx-swap="outerHTML show:none"`；无脚本时仍可整页回退。
   - `web/app.py` 用 `_is_htmx(request)`（`HX-Request: true`）分流：HTMX 请求成功/失败都返回局部片段
     200（不 303、不整页）；非 HTMX 保持原 303/400 行为与既有测试不变。成功/错误提示用 `.edit-toast`
     固定浮层，不占文档流、不造成内容位移；`preview.html` 监听 `htmx:beforeSwap` / `htmx:afterSwap`
     保存并恢复 `window.scrollX/scrollY`。

6. **提示浮层自动淡出与样式（LSYE-50 追加，不新增依赖）**：
   - `_preview_content.html` 的 `.edit-toast` 带 `data-dismiss-ms`（成功 3200ms、错误 5200ms），内部
     `.toast-card.is-success/.is-error` + `.toast-icon`（内联 SVG 对勾/感叹号）+ `.toast-text`。
   - `preview.html` 脚本在首次加载与 `htmx:afterSwap` 后调用 `scheduleToastDismiss()`：到点加
     `.is-leaving` 触发 650ms `toast-out` 淡出，随后从 DOM 移除；`prefers-reduced-motion: reduce`
     下关闭动画但仍按时移除。
   - `.edit-toast` 固定底部居中、`pointer-events: none`、圆角纸张卡片 + 左侧强调线 + 柔和阴影；
     成功卡片（`.is-success`）侧边与图标用绿色 `--success`（浅色 `#2F7D4F` / 暗色 `#7CC49A`），
     失败卡片（`.is-error`）侧边与图标用红色 `--vermilion`。

## Constitution Check

| 原则 | 本 feature 如何满足 |
|---|---|
| I Test-First | 先写 `tests/test_paper_editing.py`（删题/换题/候选不足/材料/路由/持久化/docx 一致性）；实现前必红，PR 贴红/绿输出 |
| II 打印精度 | 不改 `render/` 与 Word 样式底座；`render/` 零改动，无需打印样张 |
| III 无证据不结论 | 所有口径写死在 spec；验收命令实际执行并贴输出 |
| IV 单人维护 | 零新增依赖；逻辑集中在两个小模块，web 只做路由/持久化 |
| V 规格先行 | spec/plan/tasks 先在 `specs/005-paper-editing/` 落盘，再改代码 |

**Test-First gate**：第一条测试 `tests/test_paper_editing.py::test_preview_offers_delete_and_replace_actions`
在实现前因预览页没有「删除本题」「换一题」入口而红；随后单元测试因
`teacher_tiku.assembly.editing` / `teacher_tiku.selection.replacement` 不存在而红（均为功能未实现）。

## Test Strategy

命令（写死）：

```bash
uv run pytest -q                              # 全量（基线 311 passed）
uv run pytest -q tests/test_paper_editing.py  # 本 feature
uv run ruff check . && uv run ruff format --check .
uv run teacher-tiku validate
```

| 测试（`tests/test_paper_editing.py`） | 断言 | 覆盖 |
|---|---|---|
| `test_preview_offers_delete_and_replace_actions` | 预览 HTML 含「删除本题」「换一题」及两个 POST 路由表单 | US1/US2 入口 |
| `test_delete_question_renumbers_and_updates_totals` | 删中间题后题号 1..N 连续、题量 -1、总分按剩余题分重算 | US1 |
| `test_delete_question_removes_only_unreferenced_materials` | 删除唯一引用材料的小题后 `materials` 去掉该材料；仍被引用的保留 | US1 |
| `test_delete_last_question_in_section_is_refused` | 删最后 1 题返回中文原因、400、JSON 字节不变、docx 不删（失败不改原卷） | US1 |
| `test_delete_unknown_question_number_is_chinese_error` | 不存在的题号 → 中文 400，卷面不变 | US1 |
| `test_replacement_candidates_enforce_hard_conditions` | 候选池只含同知识点、同型同分、approved、排除已用与原题、材料形态一致、范围/卷型过滤 | US2 |
| `test_replace_question_swaps_in_place_and_keeps_invariants` | 换题后 `source_id` 变化、知识点交集非空、同型同分、无重复、题号不变 | US2 |
| `test_replace_candidates_rotate_deterministically` | 多候选时按 id 轮转而非两题来回跳 | US2 |
| `test_replace_question_with_no_candidates_is_refused_with_chinese_reason` | T16 等无候选 → 中文原因、400、JSON 与 docx 字节不变 | US2 |
| `test_replace_reading_question_maintains_section_materials` | 跨材料换阅读题：旧材料被移除、新材料映射 `title/body`、顺序首次引用、无悬空 | US2 |
| `test_replace_reading_question_with_missing_candidate_material_is_refused` | 候选材料在题库缺失 → 中文错误、原卷不变 | US2 |
| `test_delete_and_replace_routes_persist_json_and_rewrite_docx` | 改后 JSON 为题量/总分事实来源；重新下载的 `.docx` python-docx 题数与预览一致（非旧缓存） | US3 |
| `test_edit_does_not_change_seed_replay` | `seed` 不变；同 seed 重新 POST `/paper` 逐字节复现改卷前原卷 | US3 |
| `test_edit_routes_reject_cross_origin_and_bad_id_in_chinese` | 跨源 403、非法 id 404/非法题号 404、中文提示 | US3 |
| `test_edited_pages_keep_forbidden_terms_and_paths_out` | 改卷后页面无 `FORBIDDEN_TERMS` 与绝对路径；既有 `test_web.py` 全绿不放宽 | 硬规则 |
| `test_edit_forms_use_htmx_partial_swap_and_preserve_scroll` | 表单带 `hx-post`/`hx-target="#preview-content"`/`hx-swap="outerHTML show:none"` 且保留普通表单 action；页面含 `htmx:beforeSwap/afterSwap` 滚动恢复 | US4 |
| `test_htmx_delete_returns_fragment_without_full_page_flash` | HTMX 删题返回 200 局部片段（无整页外壳）、题量/总分/提示更新、JSON 落盘 | US4 |
| `test_htmx_replace_returns_fragment_with_new_question` | HTMX 换题返回 200 局部片段、新题干在片段内且旧题干消失 | US4 |
| `test_htmx_edit_failure_returns_fragment_and_keeps_paper_unchanged` | HTMX 失败（无候选/删空大题）返回 200 局部片段 + 中文错误、原卷与 `.docx` 不变 | US4 |
| `test_non_htmx_edit_keeps_redirect_fallback` | 非 HTMX 请求仍 303 重定向（无脚本回退） | US4 |
| `test_preview_without_edit_message_has_no_toast` | 无编辑消息时不渲染提示浮层 | US4 |
| `test_success_toast_has_auto_dismiss_and_polished_card` | 成功提示带 `data-dismiss-ms="3200"`、`toast-card is-success`、图标 | US4 |
| `test_error_toast_stays_longer_and_uses_error_style` | 错误提示带 `data-dismiss-ms="5200"`、`toast-card is-error`、图标 | US4 |
| `test_preview_scripts_and_css_dismiss_toast_with_slow_fade` | 页面含自动淡出脚本（`is-leaving`/`setTimeout`），CSS 含卡片样式、进出场动画与 reduced-motion | US4 |
| `test_toast_success_uses_green_and_error_uses_red` | CSS 定义 `--success`（含暗色），成功卡片/图标用 `--success`，失败卡片/图标用 `--vermilion` | US4 |

## Project Structure

```text
specs/005-paper-editing/{spec.md,plan.md,tasks.md}
src/teacher_tiku/
├── selection/replacement.py   # 候选筛选 + 轮转选取 + assert_exportable 兜底
├── assembly/editing.py        # delete_question / replace_question + 材料维护
└── web/
    ├── app.py                 # 两个 POST 路由 + 持久化 + docx 缓存失效
    ├── templates/_paper_text.html  # 每题「换一题」「删除本题」
    └── templates/preview.html  # 成功/错误提示条
tests/test_paper_editing.py    # 先于实现存在（RED）
```

**Structure Decision**：选择逻辑放 `selection/`、试卷装配放 `assembly/`、路由与文件落盘放 `web/`；
不改 `models/`、`render/`、`data/`。`README.md` 仅同步「当前状态」一句。

## Complexity Tracking

无违反项。
