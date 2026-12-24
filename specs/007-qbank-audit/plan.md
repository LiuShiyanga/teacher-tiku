# Implementation Plan: 题库只读质检（007）

**Branch**: `feat/007-qbank-audit` | **Date**: 2026-12-24 | **Spec**: [spec.md](./spec.md)

## Summary

新增只读审计包 `src/teacher_tiku/audit/`（核心 `audit_repository`、`render_markdown`、`render_json`），只通过 `load_repository` 读取数据并复用 `data.checks.check_question`、`data.validator.normalize_stem`、`models.knowledge.PinyinWhitelist`、`DictationTexts` 与 `pypinyin`；CLI `cli/main.py` 新增 `audit` 子命令（默认 Markdown→stdout，`--out` 写指定路径，`--format json` 输出结构 JSON）。零新增依赖、零数据写入；不改既有模块行为。

## 技术决定

1. **模块与数据结构**（`src/teacher_tiku/audit/qbank.py` + `__init__.py`）：
   - `AuditFinding`（frozen dataclass）：`unit: int | None`、`question_id: str | None`、`type_code: str | None`、`rule: str`、`problem: str`、`evidence: str`、`suggestion: str`；`to_dict()` 字段顺序固定。
   - `UnitSummary`：单元、审计题数、状态/题型计数、T4+T5 字母计数与标记、硬错误数、建议数。
   - `AuditReport`：范围、状态筛选、阈值、合计计数、逐单元摘要、范围字母分布/标记、`hard_errors`、`suggestions`、`checked`、`to_dict()`。
   - `audit_repository(repo, *, grade, volume, units=None, statuses=("draft",), near_threshold=0.80) -> AuditReport`：纯只读；按 `(grade, volume, unit, status)` 过滤；无匹配返回空报告；不抛数据内容异常。
2. **复用 validate/loader**：对每道审计题调用 `check_question(question, context_for(repo, question), location)`，ERROR 映射硬错误、WARNING（除 `pinyin.mismatch` 由审计拼音规则统一处理）映射建议；范围内单元文件的 `repo.load_errors` 中 ERROR 映射硬错误；不调用 `review`/`writer`。
3. **审计特定规则**（规则码稳定，写入报告证据）：
   - 选择：`choice.options-count`（draft 非 4 选项硬错误；已审 legacy 非 4 仅建议）、`choice.bracket-count`、`choice.bracket-format`、`choice.position-dependent`、`explanation.answer-conflict`（正向引用/否定答案矛盾/越界字母）、`explanation.option-quote-mismatch`（`A 项「…」` 引文实际属于另一项）；答案字母分布 `choice.answer-distribution`（建议）。
   - 结构：`structure.t1-answer`、`structure.t12-score-sum`、`structure.subquestion-count`、`pinyin.t3-hint-not-in-stem`；T7/T2/T3 基础规则复用 validate。
   - 重复：`duplicate.exact`（硬）、`duplicate.stem`（建议）、`duplicate.near`（建议，阈值参数）、`duplicate.answer-options`（硬）；用 `normalize_stem` + `SequenceMatcher`，题号对排序 `(unit, question_id, rule, evidence)` 稳定。
   - 拼音：`pinyin.blanks-missing`、`pinyin.char-count`、`pinyin.missing-tone`、`pinyin.invalid-syllable`、`pinyin.mismatch`（确定单音硬错误）、`pinyin.mismatch-ambiguous`（多音/不确定建议）；白名单 `allows(word, hint)` 放行；部分音节无声调按轻声放行。
   - 元数据：`metadata.paper-types`（只允许 midterm/final）、`metadata.draft-created-at`（draft 生成题缺 created_at）；其余复用 loader/validate。
   - 文本：`text.bom`、`text.control-char`、`text.whitespace`、`text.halfwidth-punctuation`（读原始字节与字段值，证据带文件行号/字段片段）。
4. **排序与渲染**：
   - 硬错误与建议分别按 `(unit or 0, question_id or "", rule, evidence)` 排序；重复题号对按 `(id1, id2)` 生成；JSON `ensure_ascii=False, indent=2` + 末尾换行；Markdown 表格与分节固定文案，空报告也输出四节。
   - 字母分布标记：缺字母、max−min>1、明显集中（max/total ≥ 0.5 且 total ≥ 4）；只作为建议核对并显示在总览。
5. **CLI**（`cli/main.py`）：新增 `audit` 解析器与 `_cmd_audit`；复用 `_parse_units`；`--include-approved` 与 `--all` 互斥；`--grade/--volume` 必填；`--format` 默认 markdown；`--near-threshold` 默认 0.80；`--out` 给定时写文件并只打印摘要行，否则完整报告写 stdout；参数/阈值错误返回 1；审计完成返回 0。
6. **文档**：`specs/007-qbank-audit/` 三件套；`README.md` 与 `AGENTS.md` 各加最小命令说明；不改 ADR、`data/`、既有测试断言、`.specify/memory/*`。

## Constitution Check

| 原则 | 本 feature 如何满足 |
|---|---|
| I Test-First | 先写 `tests/test_qbank_audit.py`，实现前必红（缺 `teacher_tiku.audit` 模块与 `audit` 子命令）；提交分 `test: ...（红）` 与 `feat: ...（绿）` |
| II 打印精度 | 不涉及卷面/排版/打印；不改 `render/` 与 `Layout` |
| III 无证据不结论 | 硬错误必须携带字段值/原文片段/题号对证据；不确定项归建议核对；真实审计实际执行并贴命令输出 |
| IV 单人维护 | 零新增依赖；标准库 `difflib` + 既有 `pypinyin`/pydantic/YAML；审计集中一个包、一个 CLI 子命令 |
| V 规格先行 | 先落 `specs/007-qbank-audit/{spec,plan,tasks}.md` 再写测试与实现；不修改 ADR |

**Test-First gate**：实现前 `test_cli_audit_help_lists_command_and_options` 因 `audit` 子命令不存在而红，`test_real_clean_scope_has_no_hard_errors` 等因 `teacher_tiku.audit` 不存在而红；均属功能未实现。

## Test Strategy

命令（写死）：

```bash
uv run pytest -q tests/test_qbank_audit.py
uv run pytest -q
uv run ruff check . && uv run ruff format --check .
uv run teacher-tiku validate
uv run teacher-tiku check-docs
uv run teacher-tiku audit --grade 6 --volume 1 --unit 5,6,7,8 --all --out out/audit.md
```

| 测试组（`tests/test_qbank_audit.py`） | 断言 | 覆盖 |
|---|---|---|
| 入口/范围/空范围 | CLI `--help`/参数；默认 draft vs `--include-approved` vs `--all`；grade/volume/unit 过滤；空范围退出 0 与空报告 | US1 |
| 只读保证 | `data/` 全文件 SHA-256 与文件集合运行前后一致；`--out` 只写指定路径 | US1 |
| 选择硬错误 | 解析字母矛盾/引文错位、draft 非 4 选项、多括号、位置依赖表述、答案字母分布建议 | US1/US2 |
| 结构硬错误 | T1 逐字、T2/T3 分空、T7 固定文本、T12/T15 小问分值/子问数、孤儿/悬空材料、元数据 created_at/paper_types/score/knowledge | US2 |
| 拼音 | 白名单多音（汤汤）与轻声（疙瘩/抽屉）不误报；音节数/声调缺失/确定读音错误可检出 | US2 |
| 重复 | 同题干同答案硬错误、同题干异答案建议、相同答案+选项硬错误；近似重复阈值变化与重复运行排序稳定 | US2 |
| 文本清洁 | BOM、控制字符/异常空白、中文紧邻半角标点检出 | US2 |
| 报告契约 | Markdown 四节与总览表、JSON 字段/排序/逐字节确定性、真实六上 5–8 全状态 0 硬错误 | US3 |

## Project Structure

```text
specs/007-qbank-audit/{spec.md,plan.md,tasks.md}
src/teacher_tiku/audit/__init__.py       # 导出 audit_repository/render_markdown/render_json/AuditReport
src/teacher_tiku/audit/qbank.py          # 只读审计引擎、规则、Markdown/JSON 渲染
src/teacher_tiku/cli/main.py             # 新增 audit 子命令与 _cmd_audit
tests/test_qbank_audit.py                # 先于实现（RED）
README.md、AGENTS.md                      # 最小命令说明行
```

## Complexity Tracking

无违反项。
