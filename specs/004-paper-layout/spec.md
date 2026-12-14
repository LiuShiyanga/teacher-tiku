# Feature Specification: 版式补齐——阅读材料进卷面、作文格、卷头得分框（004）

**Branch**: `004-paper-layout` | **Date**: 2026-12-14 | **Issue**: LSYE-35

## 目标

把「题库里已经有材料、有作答区类型」变成「卷面真能印」：期中卷的阅读题要带节选正文，
习作要带作文格，卷头要有得分框。交付物是**第一份真实期中卷 `.docx`**。

## 范围

### US1（P0，硬门槛）：阅读材料正文进卷面

- `Paper` 结构承载材料（`PaperSection.materials` + `Question.material_id`）。
- 组卷（`assembly/paper.py`）从题库把材料正文填进 `Paper`，不复制题面。
- 渲染（`render/docx.py`）：
  - 同一材料下多道小题，材料**只输出一次**，排在该材料第一道小题之前；
  - 材料标题加粗；正文首行缩进 2 字符、宋体、行距按 `docs/卷式规格.md` §6（12pt / 固定 22pt）；
  - 材料正文与第一道小题**不跨页分离**（`keepNext` + `cantSplit`）；
  - 中文标点/生僻字靠 `w:rFonts/@w:eastAsia`，不用文本框。

### US2（P1）：作文格（T16）

- 按 `docs/卷式规格.md` §7.5：0.8cm 格、20 列、19 行、0.5pt 全边框、格内无十字。
- 作文格**不得被分页切断**；作文格首页与该题题干同页（题干 `keepNext` 连到格子）。

### US3（P2）：卷头得分框

- 期中/期末默认开：表格（题号 / 得分 / 阅卷人），按 `docs/卷式规格.md` §2 / §9。
- 密封线：本 feature 若未完成，issue 里明确标「未完成」，不偷偷跳过。

## 不在范围

- 不改题库数据（`data/`）、不改 `web/`、不改 `specs/003-*`；不改 `docs/卷式规格.md` 的结论。
- 不做答案解析版、不做米字格。
- 不声称「Word/WPS 里看起来没问题」：只交结构级证据 + `.docx`，视觉与打印由产品主人验收。

## 验收

- `uv run pytest -q`（新增测试先红后绿）、`uv run ruff check .`、`uv run teacher-tiku validate`。
- 用真实题库组卷并渲染：`build-paper` → `render-paper` → `.docx` 附到 issue。
- 结构证据：材料正文在 `word/document.xml` 里只出现一次；作文格 19×20 且 `cantSplit`；
  同一 `Paper` 两次渲染 sha256 一致。
