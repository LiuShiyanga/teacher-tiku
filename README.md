# teacher-tiku

为小学语文教师准备的自动出题工具：按年级 / 册次 / 单元 / 课文确定范围 → 自动出题 → 自动组卷 → 排版导出**可直接打印的 Word 试卷**。

## 给谁用

开发阶段：产品主人在自己电脑上用，不联网也能出卷；后期部署给其他老师用（见 `docs/需求基线.md` §7）。

交付物是发给学生打印的纸卷，所以**排版精度（字号、行距、答题空行、田字格 / 拼音格、页边距、页码）优先级高于界面美观**。

## 当前状态

题库 + 组卷 + Word 导出已经串起来：数据模型、样例题库、校验脚本、校对口、按范围取题、**组卷引擎**（配比在数据里）、**`Paper` → `.docx` 入口**（学生卷默认不含答案；`render-paper --answer-key-out PATH` 可另写一份独立「参考答案与解析」文件）、**只绑本机的出卷界面**（选范围 → 生成 → 文字预览（在对应位置显示答案，可删题、同知识点换一题）→ **一次点击下载空白试卷与参考答案两份独立 Word**，并保留两个单独下载入口；排版以 Word 打开为准）。版式（作文格、米字格、得分框、密封线、部分层编号）仍在推进（feature 004）。

- [x] 技术选型 ADR（**暂定**：Word/WPS 渲染已实测通过，物理打印未验）：`docs/adr/0001-技术选型.md`
- [x] 需求基线与卷式规格：`docs/需求基线.md`、`docs/卷式规格.md`
- [x] 题库数据模型 ADR：`docs/adr/0002-题库数据模型.md`
- [x] 本机 Web 界面 ADR（Flask + Jinja2 + HTMX，只绑本机）：`docs/adr/0003-本机Web界面.md`
- [x] V1 范围：六年级上/下 × 期中/期末（`docs/需求基线.md` §2）
- [x] 工程约定：`AGENTS.md`
- [x] 应用骨架（CLI + 数据模型）
- [x] 题库数据层：教材目录、知识点、题型白名单、六上第七单元样例题库（21 题 / 8 种题型）
- [x] 校验脚本 + 校对口（`review export / apply / stats`）+ 按范围取题（`select`，只出 approved）
- [x] 组卷引擎（`build-paper`：`data/config/paper-profiles.yaml` 配比 → `Paper` JSON，seed 可复现）
- [x] Word 导出入口（`render-paper`：`Paper` JSON → 学生卷 `.docx`；未支持的作答区先报错并点名题号；`--answer-key-out PATH` 另写一份独立「参考答案与解析」`.docx`）
- [x] 出卷界面（`teacher-tiku web`：浏览器里选范围 → 生成 → 文字预览（**含答案，在对应位置显示**）→ 一次点击下载空白试卷与参考答案两份独立 Word（保留单独下载回退入口）；feature 006 起学生卷不含答案；默认只绑 127.0.0.1，见 ADR 0003；PDF 预览已移除（LSYE-47）：Web 只做文字预览 + 下载 Word，排版以 Word 打开为准；LSYE-50 起支持预览页手动删题与同知识点换一题）
- [x] Word 导出 spike（田字格 / 米字格 / 四线格 / 页码 / 跨页，Word 2021 LTSC 与 WPS 12.1 已实测；物理打印待有打印机时补）
- [ ] 题库铺量（六上全 8 个单元 → 一册 250–300 题；见 ADR 0002 §12）
- [ ] 卷式版式（作文格 / 米字格 / 得分框 / 密封线 / 三层编号，feature 004）

## 快速开始

```bash
uv sync
uv run teacher-tiku validate                                        # 校验整库，0 错误
uv run teacher-tiku select --grade 6 --volume 1 --paper-type final --unit 7 --type T7
uv run teacher-tiku build-paper --grade 6 --volume 1 --exam midterm --out out/paper.json
uv run teacher-tiku render-paper --in out/paper.json --out out/paper.docx
uv run teacher-tiku render-paper --in out/paper.json --out out/paper.docx --answer-key-out out/paper-answer.docx  # 另写独立答案文件
uv run teacher-tiku web --host 127.0.0.1 --port 8000             # 浏览器界面（只绑本机）
uv run teacher-tiku review stats                                    # 各单元 草稿/已审/驳回 计数
uv run teacher-tiku check-docs                                      # ADR 0002 字段清单 ↔ schema
uv run teacher-tiku audit --grade 6 --volume 1 --unit 5,6,7,8 --all --out out/audit.md  # 只读质检（默认 draft；不改 data/）
```

完整命令与退出码见 `AGENTS.md`「如何运行」。没有 `uv` 时：`python -m venv .venv` + `pip install -e .`，Windows 下设 `PYTHONUTF8=1`。

## 技术栈（详见 ADR 0001 / ADR 0002，状态以 ADR 为准）

| 项 | 选择 | 状态 |
|---|---|---|
| 语言 | Python 3.12（`uv` 管理依赖） | 已定 |
| Word 导出 | python-docx 打开 `templates/paper-base.docx` 样式底座 + lxml 直写 OOXML | **暂定（只剩物理打印）**：Word/WPS 渲染已实测通过；模板路线作为备选保留 |
| 题库 | `data/` 下 YAML 为事实来源，UTF-8 无 BOM；内存复合索引，SQLite 只做可重建索引 | **已定**（ADR 0002）：字段含来源 `own/adapted/generated`、审定状态 `draft/approved/rejected`、生成模型与提示词版本 |
| 出题 | 题库优先，缺口 LLM 生成；生成题进待校对队列（题源决策 C） | **已定**（ADR 0002） |
| 形态 | v1 本机命令行（`uv run`）+ 只绑本机的展示界面（可选，ADR 0003）；后期若部署服务器再定形态 | **v1 已定；后期待定** |
| 分发 | v1 不打包；打包形态待定 | **不承诺**单文件 exe 与包体 |

> 边界：Word/WPS 渲染与跨页已实测通过；物理打印尺寸未验。在 ADR 0001 §8.3 第 3 条通过前，不写成「打印精度已验收」。

## 文档

- `docs/adr/0001-技术选型.md` —— 为什么是 Python + python-docx，以及换栈的迁移成本
- `docs/adr/0002-题库数据模型.md` —— 题目字段、审定状态机、索引键、校对三条命令、确定性命中优先的校验规则
- `docs/adr/0003-本机Web界面.md` —— 为什么 v1 要一个只绑本机的展示界面、Flask + Jinja2 + HTMX 的取舍与边界
- `docs/需求基线.md` —— 用户与场景、V1 范围与范围外、不做清单、已拍板决策、交付形态与部署口径
- `docs/卷式规格.md` —— 一份合格的小学语文试卷长什么样：卷头、大题结构、题型清单、分值分布、字体字号行距、作答区尺寸、页数上限
- `AGENTS.md` —— 目录约定、如何运行、如何测试、如何提交

## 作者与许可

个人项目，暂未指定开源许可。
