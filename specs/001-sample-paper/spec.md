# Feature Specification: 固定样例试卷（walking skeleton）

**Feature Branch**: `001-sample-paper`

**Created**: 2026-12-11

**Status**: Draft（只实现到「测试先行」为止）

**Input**: 用户描述：「生成一份固定样例试卷」。目的是证明 `数据 → 组卷 → 渲染 → .docx` 这条链路没断，不是做完整出题功能。

## User Scenarios & Testing *(mandatory)*

### User Story 1 - 一条命令得到一份可打印的样例卷 (Priority: P1)

语文老师在仓库里跑一条命令，得到 `out/sample-paper.docx`：固定卷头、3 个大题、9 个小题、页码，能直接用 Word 打开打印。

**Why this priority**: 这是整条交付链路的端到端证据；链路不通时，后面的题库、出题、组卷都没有意义。

**Independent Test**: 删掉 `out/`，跑命令，文件出现且能打开；同一命令跑两次，文本内容一致（无生成时间戳）。

**Acceptance Scenarios**:

1. **Given** 干净的 checkout（无 `out/`），**When** 跑 `uv run teacher-tiku build-sample-paper --out out/sample-paper.docx`，**Then** 命令成功退出且文件存在、非空、是合法 zip。
2. **Given** 生成的 `.docx`，**When** 解压读 `word/document.xml`，**Then** 有卷头（`固定样例试卷` / `三年级上册` / `第二单元`）、3 个大题（以「一、」「二、」「三、」开头）、9 个小题（以 `1.`～`9.` 开头）。
3. **Given** 同一份固定数据，**When** 连续生成两次，**Then** 两次的段落文本与顺序完全一致。
4. **Given** 中文题干，**When** 检查字体设置，**Then** 每个 `w:rFonts` 都显式带 `w:eastAsia`，不靠默认值。
5. **Given** 田字格与四线三格，**When** 检查表格 XML，**Then** 田字格是 2×2 表格 + `insideH`/`insideV` 且无对角线；四线三格是 4 行等高的横线表格。

### Edge Cases

- 输出目录不存在 → 自动创建（不要求老师先建目录）。
- 目标文件已存在 → 覆盖，不报错（样例可重复生成）。
- 机器缺预设中文字体 → 回退宋体并在 stderr 提示，不阻断生成。
- 固定数据文件缺失或字段缺项 → 明确报错并指出文件与字段，不静默出半张卷。

## Requirements *(mandatory)*

- **FR-001**: 提供 CLI 子命令 `build-sample-paper`，参数 `--out <path>`，默认 `out/sample-paper.docx`；成功 exit 0，失败非 0 并给中文错误信息。
- **FR-002**: 样例内容来自固定数据文件 `data/samples/sample-paper.yaml`，不写死在代码常量里。
- **FR-003**: 输出合法 `.docx`（OOXML zip），含卷头、3 个大题、9 个小题、页脚页码域（`PAGE` 与 `NUMPAGES`）。
- **FR-004**: 田字格 = 2×2 表格 + `insideH`/`insideV`，不得出现 `w:tl2br`/`w:tr2bl`；四线三格 = 4 条横线、3 段等高；中文 run 显式设 `w:rFonts/@w:eastAsia`。
- **FR-005**: 生成过程不联网、不调用 LLM；同一输入两次生成的文本内容一致。
- **FR-006**: 排版参数（1.5cm 田字格、2cm 页边距、字号）标「暂定」，等 ADR 0001 §8.3 的 Word 实机验收与 LSYE-8 卷式确认后替换。

### Key Entities

- **SamplePaper**：固定样例数据（`data/samples/sample-paper.yaml`）：卷头字段 + 大题列表 + 小题列表（题干 / 答案 / 题型 / 格线类型 / 分值）。
- **Paper**：可渲染的试卷结构；本 feature 只构造一次固定样例，不做筛选与配比。

## Success Criteria *(mandatory)*

- **SC-001**: `uv run pytest -q` 在实现前红、实现后全绿；测试覆盖 FR-001～FR-005。
- **SC-002**: 生成命令离线在本机 10 秒内完成。
- **SC-003**: 生成的 `.docx` 被 LibreOffice 与 Word 打开、无修复提示（LibreOffice 可自动验证；Word 人工一次）。
- **SC-004**: 打印 1 份样张，按 ADR 0001 §8.3 记录田字格边长、答题线间距、页码与实纸一致。人工验收，不阻断合并，但阻断「已支持」的结论。

## Assumptions

- 固定数据是**样例**，不是真实题库；不覆盖 LSYE-3 的数据模型。
- 只做「一条命令生成一份固定卷」；选题、配比、难度、多套卷留给后续 feature。
- 渲染库与文档结构沿用 ADR 0001（python-docx + lxml），本 feature 不重新选型。
