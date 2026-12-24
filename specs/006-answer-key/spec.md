# Feature Specification: 预览页显示答案 + 一次下载空白卷与答案两份 Word（006）

**Branch**: `feat/006-answer-key` | **Date**: 2026-12-24 | **Issue**: LSYE-55

## 目标

同一份 `Paper` 产出：**预览页在对应位置显示答案**；**一次点击下载得到两个独立 `.docx`**：
空白学生卷只含卷面，参考答案与解析独立成篇（带解析、题号与当前卷面一一对应）。
同时保留两个可见的单独下载入口作回退，CLI `render-paper` 默认只出空白卷、可另写答案文件。
此前「卷末附答案页」与「预览不泄露答案」口径均已作废（2026-12-24 产品主人最新决定）。

## 用户故事与不可协商口径

### US1（P0）：预览页在对应位置显示答案

- `GET /paper/<id>` 与删题/换一题后的 HTMX 局部刷新片段都在每题对应位置显示答案，
  数据只来自当前 `out/papers/<id>.json` / `Paper` 的 `Question.answer`（不读 docx、不在 GET
  预览时生成 docx；`explanation` 不在预览展示）。
- 各题型呈现：
  - **选择题**（有 `options` 且 `answer` 为单字母 A–H）：题干保留原空白括号（`（　　）`
    不填入答案字母），字母只在正确选项高亮与题下答案块中体现；同时高亮匹配的正确选项
    （选项前缀为该字母）并标「正确答案」；题干无空白括号时保持原题干，仍显示答案块与高亮选项。
  - **T2/T3 等带 `pinyin_hints`**：按 `pinyin_hints` 顺序与 `answer_blanks`（缺失时按 `answer`
    的「；」切分）一一配对，在对应拼音提示旁显示答案文本（不加「答案」标签；标题行
    「拼音提示与答案：」保留）；多空按顺序、不漏不重复。
  - **其余题型**（T6/T7/T8–T11/T13/T14/T16 等）：在题目作答区位置显示答案块（标签「答案」+
    文本）；T16 以 `answer` 为准；答案为空时显示「（无答案）」占位，不报错。
- 答案样式与题干明显区分：强调色标签/浅底块（其余题型答案块用 `.preview-answer`、
  `.answer-tag`；选择题正确选项用 `.option-correct`），默认直接可见（不要求切换；如加切换
  也不得默认隐藏）；拼音题答案只显示答案文本，不加「答案」标签。
- 预览页给出明确提示：「当前预览含答案；下载的空白试卷不含答案。」（保留既有提示文案）。
- 改卷删题/换一题后，HTMX 片段与整页的题号、答案同步更新；多空/多小题答案与 `paper.json`
  完全一致。
- 预览仍须满足：页面无 `FORBIDDEN_TERMS`（`Paper JSON`/`seed`/`draft`/`题库`/`profile`/
  `YAML`/`approved`/`rejected`/`pydantic`，且答案文本本身不含这些词）、无外链/CDN、无 PDF/
  iframe/自动刷新、`web/` 不 `import docx`/`lxml`、GET 预览不生成 `.docx`。

### US2（P0）：数据流（解析进 `Paper`，旧数据兼容）

- `models/paper.py::Question` 保留 `explanation: str = ""`（默认空串；`extra="forbid"` 不变）。
- `assembly/paper.py::build_paper` 与 `assembly/editing.py::replace_question` 从题库
  `Question.explanation` 带出解析；删题保留原解析。
- `Paper.schema_version` **保持 1**：只新增带默认值的可选字段，旧 JSON/样例卷仍可加载，
  既有字段语义未变。
- 旧 `out/papers/*.json` 与 `data/samples/sample-paper.yaml` 无 `explanation` 时
  `explanation == ""`；渲染答案文件时只输出答案行、不丢题。**不改 `data/`**。
- `out/papers/<id>.json` 仍是事实来源：预览、学生卷与答案文件都从当前 JSON 渲染。

### US3（P1）：两个独立产物与一次点击下载两份

- **渲染入口**：`render_paper(paper, out_path, layout=DEFAULT_LAYOUT)` 只渲染空白学生卷
  （签名与行为不变，不含答案/解析/「参考答案与解析」标题/答案分节）；新增纯函数
  `render_answer_key(paper, out_path, layout=DEFAULT_LAYOUT)` 渲染独立答案 `.docx`：
  标题「参考答案与解析」（居中加粗，复用 `font_title`/`title_size_pt`），按当前 `Paper`
  大题/题号顺序输出 `{section.number}、{section.title}` 小标题与逐题
  `第 {number} 题　答案：{answer}`、可选下一行 `解析：{explanation}`（为空只出答案行、
  不丢题）；不含密封线/页眉/得分框/身份栏/作文格/作答区，只用段落无表格与浮动对象；
  复用 `Layout` 既有 `font_body`/`question_size_pt`（12pt）/`question_line_pt`（20pt）/
  纸张页边距；页脚居中「答案 第 X 页」（`PAGE` 域，从 1 起）；纯函数逐字节可复现。
- **下载路由与文件名**（各自只返回自己那份文件，不合并 Word、不返回 zip）：
  - `GET /paper/<id>/docx` → 空白学生卷；UTF-8 文件名 `{paper.title}-空白试卷.docx`
    （ASCII 回退 `paper-{id}.docx`）；
  - `GET /paper/<id>/answer-docx` → 独立答案文件；UTF-8 文件名
    `{paper.title}-参考答案与解析.docx`（ASCII 回退 `paper-{id}-answer.docx`）。
- **一次点击两份**：
  - 预览页主按钮「下载 Word 试卷」与历史页 `/papers` 每行主下载入口带
    `data-download-both`、`data-blank-url`、`data-answer-url`；本地静态脚本
    `/static/download-both.js` 拦截点击（`preventDefault`）后依次创建两个链接触发两个
    `.docx` 下载（两个 URL 各自只返回自己那份文件）；
  - 同时保留两个可见单独下载入口：「单独下载空白试卷」→ `/docx`、「单独下载参考答案」→
    `/answer-docx`（预览页与历史页都有），浏览器拦截多文件下载时可作为回退；
  - 历史页每行同样一次点击两份且回退入口可见；不引外链/CDN/前端构建链。
- **缓存与改卷**：学生卷 `out/papers/<id>.docx`、答案 `out/papers/<id>-answer.docx` 分路径；
  新建时两份都生成（先渲染成功再写 JSON，失败全清）；改卷写回 JSON 后两份缓存都删除，
  后续分别在缺失或旧于 JSON 时用当前 JSON 重建，互不串缓存，不返回旧题号/旧内容。
- **CLI**：`render-paper --in <json> --out <student.docx>` 默认只输出空白学生卷；新增
  `--answer-key-out PATH`（可选）另写独立答案文件；`--help` 与 `README.md` 同步。

## 验收（可执行）

- `uv run pytest -q` 全绿（新增/改造测试先红后绿，既有断言除本口径明确变更的两处预览答案
  断言外不放宽）；`uv run ruff check .`、`uv run ruff format --check .` 通过（基线已有未格式化
  文件不属本单）；`uv run teacher-tiku validate` 0 错 0 警告；`uv run teacher-tiku check-docs` 过。
- 真实流程：`build-paper --grade 6 --volume 1 --exam midterm --academic-year 2026-2027`
  → `render-paper --out student.docx --answer-key-out answer.docx`：空白卷无答案；答案文件
  逐题与 `paper.json` 一致；Web 生成 → 预览各题型答案可见 → 一次点击控件/两路由下载两份 →
  删题/换题 → 预览答案与两份文件同步更新、缓存不串。

## 不在范围

卷末附答案页；单独下载答案页 PDF；答案文件两栏；改题库数据或审校状态；移动端；账号；新依赖。
