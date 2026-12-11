# Feature Specification: 组卷引擎（规则 → 结构化试卷）

**Feature Branch**: `002-paper-assembly`

**Created**: 2026-12-11

**Status**: Draft（本 issue = 实现 + 验收）

**Input**: LSYE-4：「组卷是『规则 → 结构』的纯逻辑层：输入卷型、范围、分值/题型配比，输出一份满足约束的 `Paper` JSON，渲染器只消费它。」

## User Scenarios & Testing *(mandatory)*

### User Story 1 - 一条命令把题库组成一份 100 分的三部分试卷 (Priority: P1)

语文老师跑 `teacher-tiku build-paper --grade 6 --volume 1 --exam midterm --out out/paper.json`，
得到一份 100 分、三部分（积累与运用 / 阅读 / 表达）的 `Paper` JSON：题号连续、题目不重复、只含 approved 题。

**Why this priority**: 这是「出第一份真卷」的唯一逻辑缺口；没有它，渲染器只能渲染固定样例。

**Independent Test**: 用夹具题库（题量足够）跑命令，读 JSON 断言部分构成、题号连续、总分 100；同一 `--seed` 跑两次字节一致。

**Acceptance Scenarios**:

1. **Given** 夹具题库与 `data/config/paper-profiles.yaml` 的期中配比，**When** `build-paper --exam midterm`，**Then** 输出 JSON 只有 3 个 section、题号 1…N 连续、每题只出现一次、总分 = 各部分分值之和 = 100。
2. **Given** 同一命令与同一 `--seed`，**When** 连跑两次，**Then** 两个文件逐字节一致；`seed` 字段写进输出。
3. **Given** 现库（六上第七单元 18 道 approved），**When** `build-paper --exam midterm`，**Then** 非零退出，并逐条列出「哪个部分 / 哪个题型 / 缺几题」。
4. **Given** `--grade 5`，**When** `build-paper`，**Then** 非零退出，提示「V1 仅支持六年级上/下册的期中、期末卷」。

### User Story 2 - 同一份 JSON 直接出一个能打开的 .docx (Priority: P1)

老师拿上一步的 `out/paper.json` 跑 `render-paper`，得到 `.docx`；渲染器不支持某种作答区时，明确报错并列出未排版的题号，不静默出错位卷面。

**Independent Test**: 夹具 `paper.json` → `render-paper` 成功且是合法 zip；把某题的 `answer_area` 改成 `mizige` 再跑，非零退出并点名该题号、且不生成文件。

### Edge Cases

- 配比自相矛盾（部分分值 ≠ 各题型分值之和、部分之和 ≠ 满分）→ 加载与组卷都报错，不静默改分。
- 卷型配置缺档（某年级/册次/卷型没有 profile）→ 明确报出缺哪一档，不套用别的配比。
- `--units` 里的单元不在教材目录 → 数据缺口错误（退出码 1），不忽略该单元继续组卷。
- 题库题量不足 → 一次性列全所有缺题条目后失败，绝不「减几道题凑合」或「换成低分题」。
- 已存在输出文件 → 覆盖。

## Requirements *(mandatory)*

- **FR-001**: 新增 `data/config/paper-profiles.yaml`：六年级上/下册 × 期中/期末四份 profile，每份含三部分（标题、分值、各题型的题量与单题分值）。**代码里不得再有第二份分值表**，改配比只改数据。
- **FR-002**: 新增组卷引擎 `src/teacher_tiku/assembly/paper.py`：输入 `grade / volume / exam / units? / seed? / type_codes?`，输出 `Paper`；选题只从 `approved` 取，复用 `selection` 的索引与 V1 范围闸门（不另写扫描）。
- **FR-003**: 约束显式校验、失败即非零退出、异常不吞：同题不得重复；每部分至少 1 题；各部分题分之和 = 该部分分值；三部分合计 = 满分 100；题量不足给可读缺题清单。
- **FR-004**: `seed` 可复现：同 seed 两次输出逐字节一致；不给 `--seed` 用固定默认值，并把实际 seed 写进输出 JSON。
- **FR-005**: CLI `build-paper`（`--out` 默认 `out/paper.json`）与 `render-paper --in --out`；范围外参数退出码 2 并说明原因；数据错误退出码 1。
- **FR-006**: `render-paper` 遇到尚未支持的作答区必须**在写文件之前**失败并列出全部未排版题号；当前不支持的作文格按「答题横线」降级排版，并在输出里逐题列出降级项（作文格版式等 feature 003）。
- **FR-007**: 题型 → 作答区的映射写进 `data/config/question-types.yaml`（`answer_area`），组卷不硬编码。
- **FR-008**: 卷头主标题的**学年是参数**（2026-12-11 产品主人：「参数化学年，方便以后调整」）：
  默认值在 `data/config/paper-profiles.yaml` 的 `academic_year`，单次运行用
  `build-paper --academic-year 2026-2027` 覆盖；学期由册次派生（上册=第一学期，下册=第二学期）；
  实际学年写进输出 JSON。

### Key Entities

- **PaperProfile / ProfileSection / ProfileItem**：卷式配比（数据）；`data/config/paper-profiles.yaml`。
- **Paper**（复用）：可渲染试卷；`Paper` 增 `seed`、`exam`、`academic_year` 三个字段，`Paper.question` 增 `source_id`（溯源题库题目 id）。
- **QuestionGap / InsufficientQuestionsError**：缺题清单与错误类型（纯逻辑，不打印）。

## Success Criteria *(mandatory)*

- **SC-001**: `uv run pytest -q` 全绿（含 feature 001 的 7 条），新增测试覆盖 FR-001～FR-007。
- **SC-002**: 现库上 `build-paper --exam midterm` 给出缺题清单并非零退出（贴真实输出）。
- **SC-003**: 夹具题库组卷 + `render-paper` 产出可打开的 `.docx`；同 seed 两次 `Get-FileHash` 一致。
- **SC-004**: `uv run ruff check .` 通过；`render/` 之外无 `import docx` / `lxml`。

## Assumptions

- 卷式数值依据 `docs/卷式规格.md` §3.1 / §5.3 / §11；期中 30/40/30 已由产品主人确认（2026-12-11：「配比目前只是暂时的，后面可以根据需要再调整」）。
- 六下配比暂按六上同构（缺样本，等题库铺量与下册样本校准）。
- 卷头主标题的**学年/学期已参数化**（FR-008）；得分框、密封线、卷首语与「第 X 部分」三层编号仍不在本 feature，等 feature 003 的版式落定（`docs/卷式规格.md` §2 / §3.1）。
- 作文格（T16 作答区）不在本 feature，按答题横线降级并逐题提示（FR-006）。
