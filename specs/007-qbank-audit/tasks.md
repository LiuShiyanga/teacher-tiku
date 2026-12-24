# Tasks: 题库只读质检（007）

**Input**: `specs/007-qbank-audit/spec.md`、`plan.md`

**Prerequisites**: plan.md ✅、spec.md ✅

**Tests**: MANDATORY — constitution 原则 I。每个用户故事的第一组任务都是「写失败的测试」。没有先失败测试的任务不算完成。

**Organization**: US1 = 只读入口/范围/只读保证；US2 = 确定性检查与误报控制；US3 = 报告契约/CLI 输出/真实审计。

## Phase 1：测试先行（RED）— MANDATORY

- [ ] T001 [P] [US1] 写入口/范围/只读失败测试：`tests/test_qbank_audit.py` 覆盖 `audit --help`/参数解析、默认 draft vs `--include-approved` vs `--all`、grade/volume/unit 筛选、空范围退出 0 与空报告；`data/` 全文件哈希与文件集合运行前后不变；`--out` 仅写指定路径。验证：`pytest -q tests/test_qbank_audit.py` → 红（缺 `audit` 子命令与 `teacher_tiku.audit` 模块）。
- [ ] T002 [P] [US2] 写确定性检查失败测试：用 `data_copy` 副本构造对抗数据（不改真实 `data/`），覆盖选择解析字母/引文/选项数/括号/位置依赖、答案分布建议、T1/T2/T3/T7/T12/T15 结构与材料、元数据、拼音白名单/轻声/音节数/声调、重复/近似重复阈值与稳定排序、文本清洁（BOM/空白/控制字符/半角标点）。验证：红（功能未实现）。
- [ ] T003 [P] [US3] 写报告契约失败测试：Markdown 四节与总览表；JSON 字段完整、可解析、排序稳定、重复运行逐字节一致；当前 main 六上 5–8 单元全状态 0 硬错误。验证：红（功能未实现）。

> 没有这一步的 PR 视为未完成。

## Phase 2：US1 只读入口与范围（GREEN）

- [ ] T004 [US1] `src/teacher_tiku/audit/qbank.py`：`AuditFinding`/`UnitSummary`/`AuditReport` 数据类与 `audit_repository` 范围/状态筛选、空报告；只读加载 `Repository`，不写盘
- [ ] T005 [US1] `src/teacher_tiku/cli/main.py`：新增 `audit` 子命令（`--grade/--volume/--unit/--include-approved|--all/--format/--out/--near-threshold`）与 `_cmd_audit`；参数/阈值错误返回 1，审计完成返回 0
- [ ] T006 [US1] `src/teacher_tiku/audit/__init__.py` 导出公共 API；`--out` 仅写指定路径，无匹配题正常输出空报告

## Phase 3：US2 确定性检查（GREEN）

- [ ] T007 [US2] 复用 `check_question(context_for(...))` 与范围内 `repo.load_errors` ERROR；选择规则（答案/选项、解析字母引用与引文、括号、位置依赖、draft 选项数、答案字母分布建议）
- [ ] T008 [US2] 结构规则（T1、T12/T15 小问与分值合计、T3 提示嵌入、材料孤儿、T2/T3 空数）；T7/T2/T3 基础规则复用 validate
- [ ] T009 [US2] 拼音规则（`pypinyin` + `PinyinWhitelist`、轻声/多音字、音节数、声调、确定/不确定错音分级）
- [ ] T010 [US2] 重复规则（完全相同/近似 `SequenceMatcher` 阈值参数/答案+选项组合）与元数据/文本清洁规则（BOM、控制字符、异常空白、半角标点）

## Phase 4：US3 报告契约与真实审计（GREEN）

- [ ] T011 [US3] `render_markdown`/`render_json`：总览表、必须修正、建议核对、已确认无问题项；稳定排序、确定性输出、空报告四节齐备
- [ ] T012 [US3] 最小文档同步：`README.md` 与 `AGENTS.md` 各加 `audit` 命令说明；不改 ADR、`.specify/memory/*`、`data/`
- [ ] T013 [US3] 真实只读审计：`uv run teacher-tiku audit --grade 6 --volume 1 --unit 5,6,7,8 --all --out out/audit.md`，摘要贴回 issue；如有硬错误只列证据不改数据

## Phase 5：验收与交付

- [ ] T014 全量 `uv run pytest -q`、`uv run ruff check .`、`uv run ruff format --check .`（基线已有未格式化文件如实说明）、`uv run teacher-tiku validate`、`uv run teacher-tiku check-docs`
- [ ] T015 只读证明：运行审计前后 `data/` 全文件哈希不变、`git status --porcelain` 仅本单改动；分两个 commit（`test: ...（红）`、`feat: ...（绿）`）推分支提 PR（标题带 LSYE-66，停在 open），评论贴红/绿输出、验收命令与真实审计摘要、PR 链接与 CI 状态

## Dependencies & Execution Order

T001–T003（红）→ T004 → T005 → T006 → T007 → T008 → T009 → T010 → T011 → T012 → T013 → T014 → T015。

## Notes

- 不改 `data/`（测试用临时副本）、`data/config/*`、`data/knowledge/*`、`prompts/*`、`render/`、`web/`、`selection/`、`assembly/`、`review/`、既有测试断言、`.dsh/*`、`.specify/memory/*`、`docs/adr/*`、`pyproject.toml`/`uv.lock`。
- 硬错误必须有可复核证据；不确定项归「建议核对」；已知干净数据范围 0 硬错误。
- 不 approve/reject，不自动修复，不碰 `D:\teacher-tiku`。
