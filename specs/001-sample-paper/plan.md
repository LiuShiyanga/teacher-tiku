# Implementation Plan: 固定样例试卷（001）

**Branch**: `001-sample-paper` | **Date**: 2026-12-11 | **Spec**: [spec.md](./spec.md)

## Summary

一条命令把固定样例数据渲染成 `out/sample-paper.docx`：读 YAML → 构造 Paper → 渲染 `.docx`。
只证明链路（数据 → 组卷 → 渲染 → 打印），不做出题引擎、不做多套卷。

## Technical Context

**Language/Version**: Python 3.12（`uv` 管理）

**Primary Dependencies**: 运行期 `PyYAML`、`pydantic`、`python-docx`、`lxml`（ADR 0001）；开发期 `pytest`、`ruff`

**Storage**: `data/samples/sample-paper.yaml`（YAML 事实来源），无数据库

**Testing**: `uv run pytest -q`；只跑渲染相关 `uv run pytest -q -k render`

**Target Platform**: Windows 单机、离线

**Project Type**: CLI（单项目，`src/teacher_tiku/`）

**Performance Goals**: 单卷生成 < 10s（本机）

**Constraints**: 不联网、不调 LLM；`.docx` 产物写 `out/`，不进 git

**Scale/Scope**: 1 份固定样例卷：3 个大题 / 9 个小题 / 1 个田字格 / 1 个四线三格

## Constitution Check

| 原则 | 本 feature 如何满足 |
|---|---|
| I Test-First | T001 先写 `tests/test_sample_paper.py`，实现前必红；PR 贴 `uv run pytest -q` 红/绿输出 |
| II 打印精度 | 排版参数全标「暂定」；SC-004 走人工打印验收，CI 不断言视觉 |
| III 无证据不结论 | 渲染库沿用 ADR 0001；米字格不在本 feature 范围，不写「已支持」 |
| IV 单人维护 | 不新增框架：1 个 CLI 子命令 + 4 个 ADR 已定依赖 |
| V 规格先行 | plan 由 `001` spec 派生；T001 是测试任务 |

**Test-First gate**：第一条测试 = `tests/test_sample_paper.py::test_cli_writes_sample_paper`，
实现前因 `teacher_tiku.cli` 不存在而失败（red）。

## Test Strategy

| 测试 | 断言 | 覆盖 |
|---|---|---|
| `test_cli_writes_sample_paper` | exit 0，`out/sample-paper.docx` 存在、非空、是 zip | FR-001, FR-003 |
| `test_document_structure` | 卷头 `固定样例试卷`/`三年级上册`/`第二单元`；3 个大题；9 个小题 | FR-003 |
| `test_tianzige_grid` | 2×2 表格 + `insideH`/`insideV`，全文无 `tl2br`/`tr2bl` | FR-004 |
| `test_four_line_three_grid` | 4 行 × 1 列表格，行高相等（3 段等高） | FR-004 |
| `test_page_number_fields` | footer 含 `PAGE` 与 `NUMPAGES` 域 | FR-003 |
| `test_east_asia_font` | 每个 `w:rFonts` 都带 `w:eastAsia` | FR-004 |
| `test_deterministic_output` | 两次生成的段落文本列表一致 | FR-005 |

命令：`uv run pytest -q`（全量）、`uv run pytest -q -k render`（渲染结构）。

## Project Structure

### Documentation (this feature)

```text
specs/001-sample-paper/
├── spec.md
├── plan.md
└── tasks.md            # /speckit-tasks 生成
```

### Source Code (repository root)

```text
data/samples/sample-paper.yaml        # 固定样例数据（T002）
src/teacher_tiku/
├── models/paper.py                   # SamplePaper / Paper 数据结构（T003）
├── data/sample.py                    # YAML → SamplePaper（T004）
├── assembly/sample.py                # SamplePaper → Paper，固定顺序（T005）
├── render/docx.py                    # Paper → .docx（唯一碰 OOXML 的地方，T006）
└── cli/main.py                       # build-sample-paper 子命令 + 打包入口（T007）
tests/test_sample_paper.py            # 先于实现存在（T001，本 issue 已完成红）
```

**Structure Decision**: 单项目 `src/` + `tests/` 一一对应；OOXML 只允许出现在 `src/teacher_tiku/render/`（AGENTS.md 硬规则 1）。
本 feature 不需要 `data-model.md` / `contracts/`（单命令 CLI、无对外接口）。

## Complexity Tracking

无违反项：不新增依赖、不引入抽象层，只有一个 CLI 子命令。
