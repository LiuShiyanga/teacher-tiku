# Implementation Plan: [FEATURE]

**Branch**: `[###-feature-name]` | **Date**: [DATE] | **Spec**: [link]

**Input**: Feature specification from `/specs/[###-feature-name]/spec.md`

**Note**: This template is filled in by the `/speckit-plan` command; its definition describes the execution workflow.

## Summary

[Extract from feature spec: primary requirement + technical approach from research]

## Technical Context

<!--
  ACTION REQUIRED: Replace the content in this section with the technical details
  for the project. The structure here is presented in advisory capacity to guide
  the iteration process.
-->

**Language/Version**: [e.g., Python 3.11, Swift 5.9, Rust 1.75 or NEEDS CLARIFICATION]

**Primary Dependencies**: [e.g., FastAPI, UIKit, LLVM or NEEDS CLARIFICATION]

**Storage**: [if applicable, e.g., PostgreSQL, CoreData, files or N/A]

**Testing**: 一条可直接复制执行的命令（默认 `uv run pytest -q`；只跑渲染相关 `uv run pytest -q -k render`）。不要写「用 pytest」这类无法执行的描述；命令必须写进下面的 Test Strategy。

**Target Platform**: [e.g., Linux server, iOS 15+, WASM or NEEDS CLARIFICATION]

**Project Type**: [e.g., library/cli/web-service/mobile-app/compiler/desktop-app or NEEDS CLARIFICATION]

**Performance Goals**: [domain-specific, e.g., 1000 req/s, 10k lines/sec, 60 fps or NEEDS CLARIFICATION]

**Constraints**: [domain-specific, e.g., <200ms p95, <100MB memory, offline-capable or NEEDS CLARIFICATION]

**Scale/Scope**: [domain-specific, e.g., 10k users, 1M LOC, 50 screens or NEEDS CLARIFICATION]

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

[Gates determined based on constitution file]
[必须包含 Test-First 门：本 feature 的第一条测试是什么、它在实现前为什么必然失败（red）。写不出这条，不进 tasks。]

## Test Strategy（MANDATORY）

> 本仓库执行 Test-First（`.specify/memory/constitution.md` 原则 I）。没有测试的 feature 不进入 tasks。

**可执行命令**（写死，不写「用 pytest」）：

```bash
uv run pytest -q                    # 全量
uv run pytest -q -k render          # 只跑渲染相关
```

**分层与落点**：

| 层 | 测什么 | 位置 |
|---|---|---|
| 单元 / 业务 | 组卷规则、数据校验：输入 → 可断言的结构结果 | `tests/test_<module>.py` |
| 渲染结构 | 解压 `.docx` 读 XML：页码域、`w:rFonts/@w:eastAsia`、表格边框与列宽、行高 | `tests/test_render_*.py` |
| 排版视觉 | **不进 CI**：人工打印、量尺寸、记数值（见 `AGENTS.md` 打印验收） | 人工记录进 PR |

**红→绿规则**：

1. 先写会失败的测试，跑一次，把失败输出贴进 PR（red 证据）。
2. 再写实现，让同一批测试转绿；测试不得为了让实现通过而放宽断言。
3. 每个 `FR-###` / `SC-###` 至少被一条测试覆盖；覆盖不到的在 plan 里写明为什么。

## Project Structure

### Documentation (this feature)

```text
specs/[###-feature]/
├── plan.md              # This file (/speckit-plan command output)
├── research.md          # Phase 0 output (/speckit-plan command)
├── data-model.md        # Phase 1 output (/speckit-plan command)
├── quickstart.md        # Phase 1 output (/speckit-plan command)
├── contracts/           # Phase 1 output (/speckit-plan command)
└── tasks.md             # Phase 2 output (/speckit-tasks command - NOT created by /speckit-plan)
```

### Source Code (repository root)
<!--
  ACTION REQUIRED: Replace the placeholder tree below with the concrete layout
  for this feature. Delete unused options and expand the chosen structure with
  real paths (e.g., apps/admin, packages/something). The delivered plan must
  not include Option labels.
-->

```text
# [REMOVE IF UNUSED] Option 1: Single project (DEFAULT)
src/
├── models/
├── services/
├── cli/
└── lib/

tests/
├── contract/
├── integration/
└── unit/

# [REMOVE IF UNUSED] Option 2: Web application (when "frontend" + "backend" detected)
backend/
├── src/
│   ├── models/
│   ├── services/
│   └── api/
└── tests/

frontend/
├── src/
│   ├── components/
│   ├── pages/
│   └── services/
└── tests/

# [REMOVE IF UNUSED] Option 3: Mobile + API (when "iOS/Android" detected)
api/
└── [same as backend above]

ios/ or android/
└── [platform-specific structure: feature modules, UI flows, platform tests]
```

**Structure Decision**: [Document the selected structure and reference the real
directories captured above]

## Complexity Tracking

> **Fill ONLY if Constitution Check has violations that must be justified**

| Violation | Why Needed | Simpler Alternative Rejected Because |
|-----------|------------|-------------------------------------|
| [e.g., 4th project] | [current need] | [why 3 projects insufficient] |
| [e.g., Repository pattern] | [specific problem] | [why direct DB access insufficient] |
