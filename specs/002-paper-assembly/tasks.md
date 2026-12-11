# Tasks: 组卷引擎（002）

**Input**: 设计文档 `specs/002-paper-assembly/`（spec.md、plan.md）

**Prerequisites**: plan.md ✅、spec.md ✅

**Tests**: MANDATORY — 本仓库执行 Test-First（constitution 原则 I）。两个用户故事的第一组任务都是「写失败的测试」，
不得标为可选、不得跳过、不得后补。

**Organization**: US1 = 组卷（规则 → Paper JSON），US2 = 闭环渲染入口。Phase 1 = 测试先行（RED），
Phase 2 = US1 实现，Phase 3 = US2 实现，Phase 4 = 验收。

## Phase 1：测试先行（RED）— MANDATORY

- [x] T001 [P] [US1] 写 US1 的失败测试，in `tests/test_paper_assembly.py`
  - 产出：profile 自洽 / 夹具组卷 100 分 / 改配比不改代码 / 缺题清单 / 现库缺题报告 /
    同 seed 字节一致 / 不同 seed 变序 / `--units` 限范围 / draft 不入卷。
  - 验证：`uv run pytest -q tests/test_paper_assembly.py` → 全红，失败原因
    `ModuleNotFoundError: No module named 'teacher_tiku.models.paper_profile'`。
- [x] T002 [P] [US2] 写 US2 的失败测试，in `tests/test_paper_assembly.py`
  - 产出：`build-paper` 跨范围退出码 2 / `render-paper` 出 `.docx` / 不支持的作答区点名题号且不写文件 / JSON 往返。

> 没有这一步的 PR 视为未完成。

## Phase 2：实现 US1（GREEN）

- [x] T003 [P] [US1] `data/config/paper-profiles.yaml`：六上/六下 × 期中/期末四份配比（部分 / 题型 / 题量 / 单题分值）；`data/config/question-types.yaml` 增 `answer_area`（T1–T16）
- [x] T004 [P] [US1] `src/teacher_tiku/models/paper_profile.py`：pydantic 模型 + 自洽校验（部分=题型和、部分和=满分、同卷 (type, score) 不重复）；`models/paper.py` 的 `Paper` 增 `seed`/`exam`，`Question` 增 `source_id`
- [x] T005 [US1] `data/repository.py` 加载 profile；`data/validator.py` 交叉校验（题型存在、V1 启用、分值在题型区间、四档齐全）
- [x] T006 [US1] `src/teacher_tiku/assembly/paper.py`：`build_paper` + `QuestionGap` / `InsufficientQuestionsError` + `dump_paper_json` / `load_paper_json`（seed 可复现）
- [x] T007 [US1] `src/teacher_tiku/cli/main.py` 子命令 `build-paper`（`--units` / `--seed` / `--types`），缺题清单非零退出

## Phase 3：实现 US2（GREEN）

- [x] T008 [US2] `src/teacher_tiku/render/docx.py`：`unsupported_questions` / `degraded_questions`，作文格降级为答题横线并在输出逐题列出
- [x] T009 [US2] CLI 子命令 `render-paper --in --out`：先查未支持的作答区（列全、不写文件），再渲染

## Phase 4：验收

- [x] T010 跑 `uv run pytest -q`（全绿）与 `uv run ruff check .` 并修正
- [x] T011 实测：现库缺题报告、夹具组卷 + 渲染 `.docx`、同 seed 两次哈希一致（贴 PR / issue）
- [x] T013 [US1] 学年参数化（2026-12-11 产品主人追加）：
  `data/config/paper-profiles.yaml` 增 `academic_year` 默认值；`build-paper --academic-year 2026-2027` 覆盖；
  `paper_title()` 按「`{学年}学年第一/二学期{年级}语文{卷型}试卷`」生成；实际学年写进 `Paper.academic_year`。
  测试：`test_paper_title_uses_academic_year_and_semester` 等 5 条（先红后绿）。
- [ ] T012 人工：产品主人用 Word 打开附件的 `.docx` 看卷面（打印精度仍按 ADR 0001 §8.3 另行验收）

## Dependencies & Execution Order

- T001/T002（红）先做；T003 与 T004 可并行；T005 依赖 T004；T006 依赖 T005；T007 依赖 T006；
  T008 独立；T009 依赖 T006 + T008；T010–T012 最后。

## Notes

- `[P]` = 不同文件、无依赖
- 配比只放数据：「换一份配比不能改代码」是验收项，不是口头约定
- 六下配比标「暂定」：按六上同构，等下册样本与题库铺量校准
- 作文格版式等 feature 003；本轮降级为答题横线并逐题提示，不写「已支持」
