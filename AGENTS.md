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
│  ├─ selection/              # 出题：按范围 + 题型筛题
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

1. **`render/` 之外禁止出现 `docx` / `w:` / `xml` / `python-docx`**。Word 知识必须锁在渲染层。
2. **题库数据只放 `data/`**，不进代码常量、不进 prompt 文本。
3. 所有文本 **UTF-8 无 BOM**；Windows 下跑 Python 设 `PYTHONUTF8=1`。
4. 生成的 `.docx` 属于产物，写 `out/`，不进 git；只有 `templates/` 下的底座进 git。
5. 一个 PR 只做一件事；PR 描述里写清"怎么验收"（能跑的命令 / 能打开的文件）。

## 如何运行

> 当前是**骨架阶段**：仓库只有文档，`src/` 与 `pyproject.toml` 由下一个 issue 建立。以下命令在骨架落地后生效。

```bash
uv sync                          # 安装依赖（Python 3.12）
uv run teacher-tiku --help       # 命令行入口
uv run teacher-tiku build-paper \
    --grade 3 --volume 1 --unit 2 \
    --out out/三年级上册第二单元.docx
```

打印验收：用 Word 打开 `out/*.docx`，**按 A4、100% 比例**打印，量田字格边长与答题横线间距（ADR 0001 §8 第 2 条）。

## 如何测试

```bash
uv run pytest                    # 单元测试
uv run pytest -k render          # 只跑渲染相关
uv run ruff check . && uv run ruff format --check .
```

分层：

- **数据层**：YAML 结构校验（pydantic），教材目录引用完整性（课文必须属于某一单元）。
- **业务层**：给定题库 + 范围 + 配比，组卷结果可断言（题量、题型比例、分值合计）。
- **渲染层**：渲染产物是 zip，用 `lxml` 断言 XML——分节数、页码域（`w:fldSimple`/`PAGE`）、表格边框（田字格对角线 `w:tl2br`）、字体名。快照测试的基线放 `tests/snapshots/`。
- **打印精度不进 CI**：必须人工打印样张并记录（ADR 0001 R5）。没有打印样张的排版改动，视为未验收。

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
- 不要在没通过 Word 导出 spike 的情况下继续堆业务功能。
