# Feature Specification: 题库只读质检（007）

**Branch**: `feat/007-qbank-audit` | **Date**: 2026-12-24 | **Issue**: LSYE-66

## 目标

把 LSYE-59 的一次性只读质检固化为可复用的只读审计命令 `teacher-tiku audit`，供六下铺量/审校前直接按年级、册次、单元、审核状态与近似重复阈值自查；不改题库事实数据，不 approve/reject，不引新依赖。

## 用户故事与不可协商口径

### US1（P0）：只读审计入口与范围

- 命令：`teacher-tiku audit --grade 6 --volume 1 [--unit 5,6,7,8] [--include-approved | --all] [--format markdown|json] [--out PATH] [--near-threshold 0.80]`；`--unit` 逗号分隔，省略=该册全部单元；支持任意已存在数据（六上/六下/其它年级）。
- 默认为审计范围内 `review_status: draft`；`--include-approved` = draft + approved；`--all` = draft + approved + rejected；两开关互斥。
- **只读保证**：运行过程不得修改、新增、删除 `data/` 下任何文件；不写审核字段、不调用 review/selection/writer；只读加载 `Repository`；产物只写用户显式指定的 `--out` 路径（目录不存在可创建）或 stdout，不触碰其它路径。
- 无匹配题时输出合法空报告（总览 0、无硬错误/建议）并以退出码 0 正常结束。
- 退出码：0 = 审计完成（报告已生成，无论是否发现问题）；1 = 参数/加载/写 `--out` 失败；2 沿用 CLI 既有范围错误约定。

### US2（P0）：确定性检查项与误报控制

审计项至少覆盖（能复用 `load_repository` / `check_question` / `DictationTexts` / `PinyinWhitelist` / `normalize_stem` 的一律复用）：

1. **选择（T4/T5）**：答案合法单字母且指向存在选项；选项非空且互不相同；draft 生成题应为 4 个选项（已审 legacy 2/3 选项仅建议核对）；解析中显式引用的选项字母（`选 A`、`应选 B`、`A 项正确`、`不是 C`、`A 项「…」`、`A、C` 等）与当前答案/选项一致，过期引用给出旧/新字母与原文；题干恰有一个全角作答括号 `（　　）`、无多余/异形括号；题干/选项不得出现位置依赖表述（`以上都对`、`A 和 B`、`A、B`、`①②③` 等）。
2. **答案字母分布**：逐单元与范围合计统计 T4+T5 的 A/B/C/D 计数；缺字母、最大最小差 > 1、明显集中（最高字母 ≥ 50% 且题数 ≥ 4）列入「建议核对」，只报告不改数据。
3. **结构与答案对应**：`answer_blanks` 与 `answer` 用全角 `；` 连接一致；T1 题干含待抄句且与 `answer` 逐字一致；T7 默写命中同 grade/volume/unit 的 `dictation-texts`；T12/T15 材料存在且被引用、无孤儿材料，小问编号与解析小问分值合计 = `score`；T2/T3 必须有 `answer_blanks` 且空数=答案项数=拼音提示数，T3 拼音提示嵌入题干。
4. **重复/近似重复**：题干 NFC + 去空白/标点 + casefold 后完全相同：同答案=硬错误 `duplicate.exact`，不同答案=建议核对 `duplicate.stem`；`difflib.SequenceMatcher` 相似度 ≥ 阈值（默认 0.80，可参数化）为建议核对 `duplicate.near`（报告题号对与相似度）；相同 `answer` + `options` 组合为硬错误 `duplicate.answer-options`。排序确定性稳定。
5. **拼音与用字**：`pypinyin` + `pinyin-whitelist.yaml` 核对 T2/T3（及带 `pinyin_hints` 的题）与 `answer_blanks` 对应；音节数=汉字数、至少一个音节带声调（部分音节无调按轻声放行，全无调=硬错误 `pinyin.missing-tone`）、合法拼音字符；白名单允许即通过；非白名单且 pypinyin 与提示不一致时：多音字/无法确定归建议核对，确定单音不一致归硬错误。
6. **元数据与范围**：`review_status` 分布；`paper_types` 必须是 V1 合法卷型 `midterm/final`；`lesson`/`knowledge_points` 合法性、`difficulty`/`score` 区间复用既有 validate 规则；draft 生成题须有 `generated_by` / `generated_at` / `created_at`（缺 `created_at` 为硬错误 `metadata.draft-created-at`）；范围内 YAML 加载错误（schema/路径/重复 id 等）按硬错误报告。
7. **文本清洁**：审计范围内单元 YAML 必须 UTF-8 无 BOM、无控制/格式字符、无 Tab/行尾空白/连续半角空格/字段首尾空白、中文不得紧邻半角标点；仅报告可确定问题。

**误报控制**：每条硬错误必须有可复核证据（字段值/原文片段/题号对）；不确定项归「建议核对」；不改数据、结论可复现；已知干净的六上数据范围应 0 硬错误。

### US3（P1）：输出契约与稳定排序

- **Markdown（默认 stdout 或 `--out`）**依次包含：标题与范围/状态/阈值说明；`## 总览` 表（逐单元+合计：审计题数、状态分布、题型分布、T4+T5 字母分布与标记、必须修正数、建议核对数）；`## 必须修正`（逐条：单元+题 ID+题型+规则+问题+证据+建议）；`## 建议核对`；`## 已确认无问题项`。
- **JSON（`--format json`）**稳定字段：`schema_version`、`grade`、`volume`、`units`、`status_filter`、`near_duplicate_threshold`、`total`、`status_counts`、`type_counts`、`unit_summaries`、`range_choice_letter_counts`、`range_letter_flags`、`hard_errors`、`suggestions`、`checked`；finding 字段固定为 `unit/question_id/type_code/rule/problem/evidence/suggestion`。
- 所有列表按单元、题 ID、规则、证据稳定排序；同输入重复运行输出逐字节一致。

## 验收（可执行命令）

- `uv run pytest -q tests/test_qbank_audit.py` 红→绿；`uv run pytest -q` 全绿；`uv run ruff check . && uv run ruff format --check .`（基线已有未格式化文件如实说明）。
- `uv run teacher-tiku validate` 0 错 0 警告；`uv run teacher-tiku check-docs` 过。
- `uv run teacher-tiku audit --help` 列出全部参数。
- 真实只读审计：`uv run teacher-tiku audit --grade 6 --volume 1 --unit 5,6,7,8 --all --out out/audit.md` 生成报告，范围 167 题、0 硬错误；运行前后 `data/` 文件哈希不变、`git status --porcelain` 仅含本单新增/修改文件。

## 不做项

不修改 `data/` 任何题库事实数据或审校状态；不 approve/reject；不自动修复；不改 `data/config/*`、`data/knowledge/*`、`prompts/*`、`render/`、`web/`、`selection/`、`assembly/`、`review/`、既有测试断言、`.dsh/*`、`.specify/memory/*`、`docs/adr/*`；不引新依赖、不改 `pyproject.toml`/`uv.lock`；不替换 `validate`；不碰 `D:\teacher-tiku`；不含 Web UI/部署。
