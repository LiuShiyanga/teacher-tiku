# AGENTS.md

在本仓库工作的 agent 与人，先读这一页。只写**会改变行为**的运行时约定，不写愿景、不重复原则。

不可谈判的原则（Test-First、打印精度、无证据不下结论、单人维护、规格先行）在
[`.specify/memory/constitution.md`](.specify/memory/constitution.md)，开工前先读；本文件与它冲突时以它为准。
技术栈见 [`docs/adr/0001-技术选型.md`](docs/adr/0001-技术选型.md)（换栈流程由 constitution 管）。

## 工作流：SDD + TDD

一个 feature 一次推进，设计产物落在 `specs/NNN-<name>/`：

1. `/speckit-specify` → `specs/NNN-<name>/spec.md`（≤ 1 页）
2. `/speckit-plan` → `specs/NNN-<name>/plan.md`（≤ 1 页，含 Test Strategy）
3. `/speckit-tasks` → `specs/NNN-<name>/tasks.md`（第一个任务必须是失败的测试）
4. `/speckit-implement` → 先跑红测试，再写实现

- 任务清单按 `.specify/templates/tasks-template.md` 生成；该模板要求每个用户故事的第一组任务是「写失败的测试」，不得跳过、不得后补。
- 该模板与 `.dsh/skills/speckit-*` 里的默认规则冲突时，以模板与 constitution 为准。
- **不要手改 `.dsh/skills/`**：那是 spec-kit 生成的上游文件，`specify integration install/update` 会覆盖。要改规则改 `.specify/templates/`。
- 已知状态：改过 `.specify/templates/plan-template.md` / `tasks-template.md` 后，`specify integration status` 会显示 `Modified managed files: 2` 并给 WARNING——这是**有意覆写**，不要用 `specify integration upgrade --force` 把它们盖回去。
- 当前进行中的 feature = `specs/` 下编号最大的目录。

## 目录约定

```
teacher-tiku/
├─ .specify/                  # spec-kit：constitution + 模板 + 脚本（SDD 的规则来源）
├─ specs/                     # 每个 feature 的 spec.md / plan.md / tasks.md
├─ docs/adr/                  # 架构决策记录，ADR 编号只增不改顺序
├─ data/                      # 题库事实来源（YAML），进 git，不散落进代码
│  ├─ config/                 # 题型白名单 + 卷型配比（卷式规格 §4 / §5 的机器可读副本）
│  ├─ curriculum/             # 教材目录：年级/册/单元/课文（学段由年级派生）
│  ├─ knowledge/              # 知识点定义、课文映射、古诗文固定文本、拼音白名单
│  └─ questions/              # 题目：一个单元一个文件，含 materials + questions
├─ templates/                 # .docx 样式底座（Word 手工维护的资产）
├─ spikes/                    # 可丢弃实验，不进主依赖、不进 CI
├─ src/teacher_tiku/
│  ├─ models/                 # 纯数据结构（pydantic），无 IO、无 Word
│  ├─ data/                   # YAML 读取/校验/行级回写 + 内存复合索引
│  ├─ review/                 # 校对口：review export / apply / stats
│  ├─ selection/              # 出题：按范围取题（只读 approved）+ 导出断言
│  ├─ assembly/               # 组卷：规则（配比）→ Paper，含 Paper JSON 读写
│  ├─ render/                 # Paper → .docx（唯一允许出现 OOXML）
│  ├─ web/                    # 界面层：只做表单/路由/下载，调用 selection/assembly/render
│  └─ cli/                    # 命令行入口
├─ tests/                     # 与 src/ 对应，先于实现存在（单元 + 渲染结构测试）
└─ pyproject.toml
```

命名：

- 包内模块用 `snake_case`，类用 `PascalCase`，常量 `UPPER_SNAKE`。
- 文件名、分支名用 ASCII，**不在标识符里用中文**；中文只出现在数据与文档里。
- 题目/试卷的字段名用英文（`stem`、`answer`、`difficulty`），值可以是中文。
- 数据文件用 `kebab-case.yaml`，例如 `data/questions/grade-3-vol-1/unit-2.yaml`。

硬规则：

1. **业务代码（`render/` 之外）不得 `import python-docx` / `lxml`，不得构造或解析 OOXML。** 渲染测试不受此限：允许解压渲染产物、读取并断言 XML（页码域、字体、边框、行高），否则渲染验收无法写；`render/` 内可自由使用这两个库。
2. **题库数据只放 `data/`**，不进代码常量、不进 prompt 文本。
3. 所有文本 **UTF-8 无 BOM**；Windows 下跑 Python 设 `PYTHONUTF8=1`。
4. 生成的 `.docx` 属于产物，写 `out/`，不进 git；只有 `templates/` 下的底座进 git。
5. 一个 PR 只做一件事；能独立合并、独立验收的改动才放在同一个 PR；PR 描述里写清"怎么验收"（能跑的命令 / 能打开的文件）。
6. **未决的产品决策不写成结论。** 题源（LSYE-7）、数据模型、打包/部署形态未定前，新方案一律标「暂定」并注明等哪个 issue；卷式以 `docs/卷式规格.md` 为准。
7. **V1 只支持六年级上/下册的期中、期末卷与 T1–T16 题型**；入口选了范围外的年级/卷型必须**直接报错并说明原因**，不得悄悄套用六年级参数（`docs/需求基线.md` §2 / §3）。
8. **组卷的分值/题型/题量只写 `data/config/paper-profiles.yaml`**：代码里不得有第二份分值表，换配比不改代码；题型→作答区写 `data/config/question-types.yaml` 的 `answer_area`。
9. **`web/` 不得 `import docx` / `lxml`**，也不得自己拼 OOXML：它只调用 `selection` / `assembly` / `render`，卷面逻辑只有 `render/` 一份。`tests/test_web.py` 里有一条源码扫描测试（AST）兜住这条规则。

## 格线术语（写测试前先对准）

术语必须和 ADR 0001 §3.1 一致，否则结构断言会固化错误图形。

```
田字格：外框 + 居中十字（没有对角线）

┌────────┬────────┐
│        │        │
├────────┼────────┤   ← 只有横、竖两条中线
│        │        │
└────────┴────────┘

米字格：外框 + 居中十字 + 两条整格对角线
（对角线从整格外角连到对角，不是四个子格各画一个叉）

╲┌────────┬────────┐╱
 ╲│        │        │╱
  ├────────┼────────┤
 ╱│        │        │╲
╱ └────────┴────────┘ ╲
```

- 田字格：2×2 表格，外框 + `insideH` / `insideV`；**不得**出现 `w:tl2br` / `w:tr2bl`。
- 米字格：在 2×2 表格的四个子格各放**一条**方向正确的对角线（左上/右下 `tl2br`，右上/左下 `tr2bl`）；每个子格放两条会打印成四个叉。
- 四线三格：4 条横线、3 段等距；声调符号不得被上/下格线裁切。
- 米字格对角线在 LibreOffice 下不渲染，但 **Word 2021 LTSC 与 WPS 12.1 已实测会渲染**（ADR 0001 §8.2）；LO 只能用于结构断言，不能当渲染判据。

## 如何运行

> 当前有：题库数据层 + 校对口 + 按范围取题 + **组卷**（`build-paper`，配比在 `data/config/paper-profiles.yaml`）+ **Word 导出入口**（`render-paper`）+ **只绑本机的出卷界面**（`web`，ADR 0003）。作文格、米字格、得分框、密封线等版式留 feature 004。

```bash
uv sync                                   # 安装依赖（Python 3.12），首次会生成 uv.lock
uv run teacher-tiku --help                # 命令行入口

# 1) 校验整库（有错误退出码 1；警告不算失败）
uv run teacher-tiku validate

# 2) 校对口三条命令（ADR 0002 §10）
uv run teacher-tiku review export --out out/review-2026-12-11.csv
uv run teacher-tiku review apply out/review-2026-12-11.csv --reviewer 刘老师
uv run teacher-tiku review stats

# 3) 按「单元 + 题型」取题（只出 approved）
uv run teacher-tiku select --grade 6 --volume 1 --paper-type final --unit 7 --type T7
uv run teacher-tiku select --grade 6 --volume 1 --paper-type final --unit 7 --include-drafts  # 预览

# 4) 组卷 → Paper JSON → .docx（题量不足时列缺题清单并非零退出；
#    学年没有默认值，必须显式 --academic-year 2026-2027，不给就报错）
uv run teacher-tiku build-paper --grade 6 --volume 1 --exam midterm --out out/paper.json
uv run teacher-tiku build-paper --grade 6 --volume 1 --exam midterm --units 7 --seed 42 --out out/paper.json
uv run teacher-tiku render-paper --in out/paper.json --out out/paper.docx

# 5) 浏览器界面（默认只绑本机；学年默认值按当前日期推导、可在页面改，请求必须显式带回）
uv run teacher-tiku web --host 127.0.0.1 --port 8000

# 6) 文档与 schema 是否同步
uv run teacher-tiku check-docs

# 7) 只读质检（默认只审计 draft；--include-approved / --all；只写 --out 或 stdout，不改 data/）
uv run teacher-tiku audit --grade 6 --volume 1 --unit 5,6,7,8 --all --out out/audit.md
```

退出码：`0` 成功、`1` 校验/数据错误（含题量不足、试卷 JSON 不合法、作答区未实现）、`2` 超出 V1 范围（非六年级，或单元卷/专项卷）。

> 没有 `uv` 的环境（或离线安装）：`python -m venv .venv` + `pip install -e .`，然后直接调 `.venv/Scripts/teacher-tiku.exe`。Windows 下把 `PYTHONUTF8=1` 设上，避免控制台编码炸。

打印验收：Word 导出落地后，用 Word 打开 `out/*.docx`，**按 A4、100% 比例**打印，按 ADR 0001 §8.3 的步骤记录（田字格边长、答题线间距、跨页完整性、页码与实纸一致）；Word 与最低支持版本 WPS 各过一次。

## 如何测试

测试先行（constitution 原则 I），命令固定为：

```bash
uv run pytest -q                 # 全量
uv run pytest -q -k render       # 只跑渲染相关
uv run ruff check . && uv run ruff format --check .
```

分层：

- **数据层**：YAML 结构校验（pydantic）+ 内容规则（答案非空、选择题自洽、默写逐字命中、知识点必须挂课文、分值在题型区间）；教材目录引用完整性（课文必须属于某一单元）。拼音与 `pypinyin` 不一致**只警告**，见 ADR 0002 §9。
- **校对口**：CSV 往返（列冻结）、并发快照冲突、退回 draft 的原因必须可读。
- **业务层**：给定题库 + 范围 + 配比，组卷结果可断言（题量、题型比例、分值合计）。
- **文档一致性**：`teacher-tiku check-docs` 断言 ADR 0002 的字段清单与 pydantic 模型双向一致（schema 有、ADR 无 / 反之都失败）。改字段必须两边同步。
- **渲染层**：渲染产物是 zip，测试可解压读取 XML——断言分节数、页码域（`w:fldSimple` / `PAGE` / `NUMPAGES`）、`w:rFonts/@w:eastAsia`、表格边框与固定列宽、行高、`cantSplit` / `keepNext`。田字格断言外框 + 居中十字（不得有对角线）；米字格另断言 `w:tl2br` / `w:tr2bl` 按整格成对（不是每个子格两条）；四线三格量 3 段等距。快照基线放 `tests/snapshots/`。
- **打印精度不进 CI**：必须人工按 ADR 0001 §8.3 打印并记录；Word/WPS 渲染已实测通过，但**物理打印未验收前不得写「打印精度已通过」**。没有打印样张的排版改动，视为未验收。

## 如何提交

1. 从 `main` 拉分支：`feat/...`、`fix/...`、`docs/...`。
2. 提交信息用 Conventional Commits：`feat: 按单元筛选题目`、`fix: 田字格边长在楷体下偏大`。
3. 仅项目主人可以合并到 `main`；agent 一律提 PR，不直接推 `main`。
4. 改了 `templates/` 或 `render/`，PR 描述里附**打印样张截图**与实测尺寸。
5. 改了 ADR 决策，PR 里同步更新 `README.md` 的技术栈表。
6. 测试与实现分两个 commit：先 `test: ...（红）` 再 `feat: ...（绿）`；PR 描述贴 `uv run pytest -q` 的红 / 绿输出。

## 不要做的事

- 不要为了"架构漂亮"引入需要长期照料的组件（队列、消息总线、微服务、容器编排）。
- 不要做账号、多租户、在线协作——v1 是「每个老师各自单机」的单用户形态；后期服务器部署也不引入账号与权限体系，多人使用形态（多台单机 / 一个服务多人访问同一套题库）等部署时再定（`docs/需求基线.md` §7）。
- 不要把题库数据塞进代码或 prompt。
- 不要在物理打印验收（ADR 0001 §8.3 第 3 条）完成前声称打印精度已通过。
- 不要在打包/部署形态未定时把它写成结论，标「暂定」并注明等哪个 issue；题源与数据模型已由 ADR 0002 定案（LSYE-7 / LSYE-8 已关闭），卷式见 `docs/卷式规格.md`，不再标「暂定」。
- 不要把 `.specify/templates/` 里强制的测试任务改回「可选」，也不要为了让实现通过而放宽断言。
- 不要绕过 `selection` / `review` 直接读 YAML 取题：`approved` 闸门与并发保护都在那两层里。
- 不要把 draft 题放进任何要发给学生的产物；`selection.export_guard.assert_exportable` 是执行点。
