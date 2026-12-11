# Implementation Plan: 组卷引擎（002）

**Branch**: `002-paper-assembly` | **Date**: 2026-12-11 | **Spec**: [spec.md](./spec.md)

## Summary

把「卷型配比」从代码里搬到 `data/config/paper-profiles.yaml`，新增组卷引擎
`assembly/paper.py`：按配比从 `selection` 的 approved 题库里选题 → 拼 `Paper` → 写 JSON；
再加 `render-paper` 入口，把 JSON 交给已有 `render/docx.py`。

## Technical Context

**Language/Version**: Python 3.12（`uv` 管理）

**Primary Dependencies**: 运行期沿用 ADR 0001（`PyYAML` / `pydantic` / `python-docx` / `lxml`）；
**本 feature 不新增任何依赖**（随机打乱用标准库 `random.Random`）。

**Storage**: `data/config/paper-profiles.yaml`（配比事实来源）+ `data/config/question-types.yaml`（题型 → 作答区）；产物 `out/paper.json` / `out/*.docx` 不进 git

**Testing**: `uv run pytest -q`；渲染相关 `uv run pytest -q -k render`

**Target Platform**: Windows 单机、离线

**Performance Goals**: 单卷组卷 < 1s

**Constraints**: 不联网、不调 LLM；`render/` 之外不碰 OOXML；退出码 0/1/2 沿用 README

**Scale/Scope**: 六年级上/下册 × 期中/期末 4 份 profile；18 道现库题 + 夹具题库

## Constitution Check

| 原则 | 本 feature 如何满足 |
|---|---|
| I Test-First | T001 先写 `tests/test_paper_assembly.py`（14 条），实现前必红；PR 贴红/绿输出 |
| II 打印精度 | 只产出结构与 JSON；不新增版式参数；作文格降级并逐题提示，不声称「已支持」 |
| III 无证据不结论 | 六下配比标「暂定」；卷头/部分层版式留给 feature 003，不写结论 |
| IV 单人维护 | 零新增依赖；引擎是纯函数 + 一个数据文件 |
| V 规格先行 | 本 plan 由 002 spec 派生；T001 是测试任务 |

**Test-First gate**：第一条测试 = `tests/test_paper_assembly.py::test_paper_profiles_config_is_complete_and_consistent`，
实现前因 `teacher_tiku.models.paper_profile` 不存在而失败（red）。

## Test Strategy

| 测试 | 断言 | 覆盖 |
|---|---|---|
| `test_paper_profiles_config_is_complete_and_consistent` | 四档 profile 齐全，配比自洽（部分=题型和，部分和=100） | FR-001 |
| `test_build_paper_from_fixture_produces_three_sections_at_100` | 3 部分、题号 1…N、无重复、总分 100 | FR-002, FR-003 |
| `test_build_paper_is_config_driven` | 改 profile（不改代码）→ 卷面构成随之改变 | FR-001 |
| `test_insufficient_questions_reports_section_type_and_count` | 缺题清单含部分/题型/缺几题 | FR-003 |
| `test_real_repository_midterm_reports_shortfall` | 现库真实缺题报告 | FR-003, SC-002 |
| `test_same_seed_writes_byte_identical_json` | 两文件 sha256 相同，JSON 含 seed | FR-004 |
| `test_seed_changes_question_order` | 不同 seed 题序不同 | FR-004 |
| `test_units_limit_scope` | `units=[7]` 只取第七单元；`units=[6]` 缺题 | FR-002 |
| `test_draft_questions_never_enter_paper` | draft 题 id 不出现 | FR-002 |
| `test_out_of_scope_grade_exits_2_with_readable_message` | 退出码 2 + 中文原因 | FR-005 |
| `test_render_paper_from_json_writes_docx` | 合法 zip、含三部分与题号 | FR-005 |
| `test_render_paper_refuses_unsupported_answer_area_and_lists_questions` | 退出码 1、点名题号、不写文件 | FR-006 |
| `test_paper_json_roundtrip` | dump→load 等值 | FR-005 |
| `test_validate_flags_broken_profile` | 坏配比被 `validate` 抓住 | FR-001, FR-003 |

命令：`uv run pytest -q`（全量）、`uv run pytest -q tests/test_paper_assembly.py`（本 feature）。

## Project Structure

### Documentation (this feature)

```text
specs/002-paper-assembly/{spec.md,plan.md,tasks.md}
```

### Source Code (repository root)

```text
data/config/paper-profiles.yaml        # 卷型配比（T002）
data/config/question-types.yaml        # 增 answer_area（T002）
src/teacher_tiku/
├── models/paper_profile.py            # Profile / Section / Item + 自洽校验（T003）
├── models/paper.py                    # Paper 增 seed/exam；Question 增 source_id（T003）
├── data/repository.py                 # 加载 paper-profiles.yaml（T004）
├── data/validator.py                  # 配比 ↔ 题型白名单交叉校验（T004）
├── assembly/paper.py                  # 组卷引擎 + 缺题清单 + JSON 读写（T005）
├── render/docx.py                     # 作答区支持检查 + 作文格降级（T006）
└── cli/main.py                        # build-paper / render-paper（T007）
tests/test_paper_assembly.py           # 先于实现存在（T001）
```

**Structure Decision**: 组卷是纯逻辑（`assembly/`，无 IO 依赖 OOXML）；JSON 读写留在 `assembly/paper.py`
（产物序列化，不是题库 IO）；渲染能力检查放 `render/`（唯一知道 OOXML 能力的地方）。

## Complexity Tracking

无违反项：不新增依赖、不引入框架；配比进数据是为了「换配比不改代码」，不是抽象层。
