# Tasks: 固定样例试卷（001）

**Input**: 设计文档 `specs/001-sample-paper/`（spec.md、plan.md）

**Prerequisites**: plan.md ✅、spec.md ✅

**Tests**: MANDATORY — 本仓库执行 Test-First（constitution 原则 I）。用户故事的第一组任务是「写失败的测试」，
不得标为可选、不得跳过、不得后补。

**Organization**: 本 feature 只有一个用户故事（US1）。Phase 1 = 测试先行（RED），Phase 2 = 实现（GREEN），Phase 3 = 验收。

## Phase 1：测试先行（RED）— MANDATORY

- [x] T001 [US1] 写 feature 001 的失败测试，含运行它们所需的最小配置（`pyproject.toml` 的 `[dependency-groups]` + `[tool.pytest.ini_options]`），in `tests/test_sample_paper.py`
  - 产出：7 条测试——CLI 出文件 / 文档结构 / 田字格 / 四线三格 / 页码域 / 东亚字体 / 确定性。
  - 验证：`uv run pytest -q` → `7 failed`，失败原因是 `ModuleNotFoundError: No module named 'teacher_tiku'`（red 证据贴 PR 描述）。
  - 不得跳过：没有这一步的 PR 视为未完成。

## Phase 2：实现（GREEN）

- [ ] T002 [P] [US1] 建固定样例数据 `data/samples/sample-paper.yaml`：卷头 + 3 大题 + 9 小题（题干 / 答案 / 题型 / 格线类型 / 分值），标注「样例，非真题」
- [ ] T003 [P] [US1] 定义数据结构 `src/teacher_tiku/models/paper.py`：`SamplePaper` / `Paper`（pydantic），无 IO、无 Word
- [ ] T004 [US1] 读 YAML → `SamplePaper`，含字段校验与中文报错，in `src/teacher_tiku/data/sample.py`
- [ ] T005 [US1] `SamplePaper` → `Paper`，固定顺序组卷，in `src/teacher_tiku/assembly/sample.py`
- [ ] T006 [US1] `Paper` → `.docx`：卷头、3 大题、9 小题、田字格、四线三格、页脚 `PAGE` / `NUMPAGES` 域、`w:rFonts/@w:eastAsia`，in `src/teacher_tiku/render/docx.py`（唯一允许碰 OOXML）
- [ ] T007 [US1] CLI 子命令 `build-sample-paper --out`，in `src/teacher_tiku/cli/main.py`；补 `[project.scripts]` 入口与打包配置，使 `uv run teacher-tiku` 可用；`uv run pytest -q` 转绿（green 证据贴 PR）

## Phase 3：验收

- [ ] T008 跑 `uv run ruff check . && uv run ruff format --check .` 并修正
- [ ] T009 人工：Word 打开 `out/sample-paper.docx` 无修复提示；按 ADR 0001 §8.3 打印 1 份，记录田字格边长 / 答题线间距 / 页码（SC-004，阻塞「已支持」的结论，不阻塞合并）

## Dependencies & Execution Order

- T001 完成（红）后才允许 T002+；T001 已完成。
- T002 与 T003 可并行；T004 依赖 T003；T005 依赖 T004；T006 依赖 T005；T007 依赖 T006；T008 在 T007 之后；T009 在 T007 之后随时可做。

## 实现策略

先让 7 条测试全绿（T002–T007），再做 ruff 与人工打印验收。
LSYE-11 只交付 T001（测试链已通），T002–T009 留给后续 issue 实现。

## Notes

- `[P]` = 不同文件、无依赖
- 题库数据不写死：样例数据放 `data/samples/`
- 排版参数（1.5cm 田字格 / 2cm 页边距）按 spec FR-006 标「暂定」
