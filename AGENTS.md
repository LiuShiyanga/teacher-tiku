# AGENTS.md

在本仓库工作的 agent 与人，先读这一页。只写**会改变行为**的约定，不写愿景。

技术栈以 `docs/adr/` 里最新的 ADR 为准（当前：[ADR 0001](docs/adr/0001-技术选型.md)）。**换栈必须先改 ADR，再动代码。**

## 目录约定

```
teacher-tiku/
├─ docs/adr/                  # 架构决策记录，ADR 编号只增不改顺序
├─ data/                      # 题库事实来源（YAML），进 git，不散落进代码
│  ├─ curriculum/             # 教材目录：学段/年级/册/单元/课文
│  ├─ knowledge/              # 知识点定义与课文映射
│  └─ questions/              # 题目：题干/答案/解析/题型/难度
├─ templates/                 # .docx 样式底座（Word 手工维护的资产）
├─ src/teacher_tiku/
│  ├─ models/                 # 纯数据结构（pydantic），无 IO、无 Word
│  ├─ data/                   # YAML 读取/校验 → SQLite 索引
│  ├─ selection/              # 出题（暂定：等 LSYE-7 决定检索 / 生成 / 混合）
│  ├─ assembly/               # 组卷：题量/配比/分值/难度 → Paper
│  ├─ render/                 # Paper → .docx（唯一允许出现 OOXML）
│  └─ cli/                    # 命令行入口
├─ tests/                     # 单元测试 + 渲染快照测试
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
5. 一个 PR 只做一件事；PR 描述里写清"怎么验收"（能跑的命令 / 能打开的文件）。
6. **未决的产品决策不写成结论。** 题源（LSYE-7）、数据模型、打包/部署形态未定前，新方案一律标「暂定」并注明等哪个 issue；卷式以 `docs/卷式规格.md` 为准。
7. **V1 只支持六年级上/下册的期中、期末卷与 T1–T16 题型**；入口选了范围外的年级/卷型必须**直接报错并说明原因**，不得悄悄套用六年级参数（`docs/需求基线.md` §2 / §3）。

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

> 当前是**骨架阶段**：仓库只有文档，`src/` 与 `pyproject.toml` 由下一个 issue 建立。以下命令在骨架落地后生效。

```bash
uv sync                          # 安装依赖（Python 3.12）
uv run teacher-tiku --help       # 命令行入口
uv run teacher-tiku build-paper \
    --grade 6 --volume 1 --exam midterm \
    --out out/六年级上册期中.docx
```

打印验收：用 Word 打开 `out/*.docx`，**按 A4、100% 比例**打印，按 ADR 0001 §8.3 的步骤记录（田字格边长、答题线间距、跨页完整性、页码与实纸一致）；Word 与最低支持版本 WPS 各过一次。

## 如何测试

```bash
uv run pytest                    # 单元测试
uv run pytest -k render          # 只跑渲染相关
uv run ruff check . && uv run ruff format --check .
```

分层：

- **数据层**：YAML 结构校验（pydantic），教材目录引用完整性（课文必须属于某一单元）。
- **业务层**：给定题库 + 范围 + 配比，组卷结果可断言（题量、题型比例、分值合计）。
- **渲染层**：渲染产物是 zip，测试可解压读取 XML——断言分节数、页码域（`w:fldSimple` / `PAGE` / `NUMPAGES`）、`w:rFonts/@w:eastAsia`、表格边框与固定列宽、行高、`cantSplit` / `keepNext`。田字格断言外框 + 居中十字（不得有对角线）；米字格另断言 `w:tl2br` / `w:tr2bl` 按整格成对（不是每个子格两条）；四线三格量 3 段等距。快照基线放 `tests/snapshots/`。
- **打印精度不进 CI**：必须人工按 ADR 0001 §8.3 打印并记录；Word/WPS 渲染已实测通过，但**物理打印未验收前不得写「打印精度已通过」**。没有打印样张的排版改动，视为未验收。

## 如何提交

1. 从 `main` 拉分支：`feat/...`、`fix/...`、`docs/...`。
2. 提交信息用 Conventional Commits：`feat: 按单元筛选题目`、`fix: 田字格边长在楷体下偏大`。
3. 仅项目主人可以合并到 `main`；agent 一律提 PR，不直接推 `main`。
4. 改了 `templates/` 或 `render/`，PR 描述里附**打印样张截图**与实测尺寸。
5. 改了 ADR 决策，PR 里同步更新 `README.md` 的技术栈表。

## 不要做的事

- 不要为了"架构漂亮"引入需要长期照料的组件（队列、消息总线、微服务、容器编排）。
- 不要做多租户、权限、协作——产品只有一个用户。
- 不要把题库数据塞进代码或 prompt。
- 不要在物理打印验收（ADR 0001 §8.3 第 3 条）完成前声称打印精度已通过。
- 不要在 LSYE-7 未决或打包/部署形态未定时，把题源、数据模型或打包形态写成结论；标「暂定」并注明等哪个 issue。
