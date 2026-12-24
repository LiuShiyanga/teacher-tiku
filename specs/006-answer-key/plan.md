# Implementation Plan: 预览页显示答案 + 一次下载空白卷与答案两份 Word（006）

**Branch**: `feat/006-answer-key` | **Date**: 2026-12-24 | **Spec**: [spec.md](./spec.md)

## Summary

保留 `Paper.Question.explanation` 数据流；`render_paper` 只渲染空白学生卷，新增纯函数
`render_answer_key` 渲染独立答案 `.docx`。Web 预览上下文给每题补充答案显示模型（选择题保留
原题干空括号+高亮选项、T2/T3 拼音与多空答案配对且不加「答案」标签、其余题答案块），模板/CSS
渲染答案与提示；下载
主入口带 `data-download-both` 属性，本地 `static/download-both.js` 一次点击依次触发两个
`.docx` 下载，另留两个单独下载回退入口；历史页同样。缓存双路径、改卷后都失效重建。CLI
`render-paper` 新增 `--answer-key-out PATH`。不新增依赖、不改 `data/`、不改 `Layout` 默认值。

## 技术决定

1. **模型/数据**：`models/paper.py::Question` 保留
   `explanation: str = Field(default="", description="解析（独立答案文件渲染；旧 Paper JSON 无此字段时为空）")`；
   `SCHEMA_VERSION = 1` 不变（新增可选字段带默认值，旧卷兼容）。`assembly/paper.py` 与
   `assembly/editing.py::_paper_question_from_bank` 构造 `PaperQuestion` 时带出
   `explanation=bank_question.explanation`；删题保留字段。
2. **渲染**：`src/teacher_tiku/render/docx.py`
   - `render_paper` 保持原签名与原行为（空白学生卷）。
   - 新增 `render_answer_key(paper, out_path, layout=DEFAULT_LAYOUT) -> Path`：
     `Document()` → `_configure_document` → 标题「参考答案与解析」（居中加粗，`font_title`/
     `title_size_pt`）→ 各大题小标题（`{number}、{title}`，`section_size_pt` 加粗）→ 逐题
     `_write_answer_entry`（答案行 `第 N 题　答案：…`，解析非空时 `解析：…`，`font_body`/
     `question_size_pt`/固定 `question_line_pt`/段前 `question_space_before_pt`）→ 独立页脚
     「答案 第 PAGE 页」（`ooxml.add_field`，`font_pinyin`/`footer_size_pt`，无 `NUMPAGES`）→
     1pt 收尾段落 → `_save_deterministic`。不调用卷头/密封线/作答区，不产生表格/页眉/浮动对象。
3. **Web 预览答案**：`src/teacher_tiku/web/app.py::_preview_question` 增加：
   - `stem_display`：保留原题干（选择题不再把答案字母填进空白括号，`stem_display == stem`）；
   - `correct_option`：与字母前缀匹配的选项文本（`answer` 匹配 `^[A-Ha-h]$`）；模板给该选项
     加 `.option-correct` 与「（正确答案）」标记；
   - `pinyin_pairs`：`pinyin_hints` 与 `answer_blanks`（缺失时按 `answer` 的「；」切分）
     按索引配对为 `{hint, answer}`，模板在拼音提示旁显示答案文本（不加「答案」标签）；
   - `answer`（空时 `"（无答案）"`）与 `answer_is_empty`；非 `pinyin_pairs` 题显示
     `.preview-answer` 答案块（含 `.answer-tag`「答案」）。
   - 预览不读取 docx、不调用渲染函数；保持 GET 预览不生成 `.docx`。
4. **Web 模板/静态**：
   - `templates/_preview_content.html`：保留既有提示文案，新增提示
     「当前预览含答案；下载的空白试卷不含答案。」；主按钮「下载 Word 试卷」保留
     `href="/paper/{{ paper_id }}/docx"` 并加 `data-download-both`、`data-blank-url`、
     `data-answer-url`；新增可见回退链接「单独下载空白试卷」「单独下载参考答案」。
   - `templates/_paper_text.html`：题干用 `block.stem_display`；正确选项高亮；拼音配对答案文本
     （不加 `.answer-tag`）；其余题答案块；保留「换一题」「删除本题」HTMX 表单不变。
   - `templates/papers.html`：每行主入口带同样的 `data-download-both`/URL 属性与两个回退链接。
   - 新增本地静态 `static/download-both.js`（委托点击，依次创建隐藏 `<a download>` 并
     `.click()`，`setTimeout` 间隔触发两次），在 `base.html` 引用 `/static/download-both.js`；
     无外链/CDN。
   - `static/app.css`：新增答案块/标签/正确选项/答案提示样式（用既有 `--vermilion`/`--wash`
     等 token，暗色主题沿用变量）。
5. **Web 下载与缓存**：`web/app.py`
   - `_answer_docx_path(out_root, paper_id)` = `out/papers/<id>-answer.docx`；
     `_cache_is_stale(path, json_path)` 共用；`_ensure_docx` 只调 `render_paper`；
     新增 `_ensure_answer_docx` 只调 `render_answer_key`。
   - `_save_new_paper` 渲染学生卷 + 答案文件，再写 JSON，同步两份 mtime；失败清理 JSON 与
     两份 `.docx`。`_save_edited_paper` 写 JSON 后删除两份缓存。
   - 新增 `GET /paper/<paper_id>/answer-docx`（answer 文件，UTF-8 文件名
     `{title}-参考答案与解析.docx`），`GET /paper/<paper_id>/docx` 只返回空白卷（UTF-8 文件名
     `{title}-空白试卷.docx`）。
6. **CLI**：`cli/main.py` 的 `render-paper` 新增 `--answer-key-out PATH`（默认 `None`）；
   先写学生卷，给出路径时再调 `render_answer_key`；同步 `--help` 与输出提示。
7. **文档**：`specs/006-answer-key/` 三件套；`docs/卷式规格.md` §8 规则 5 与新增 §8.1 答案
   文件小节；`docs/adr/0001-技术选型.md` §6 规则 3 兼容说明；`README.md` 当前状态与命令；
   既有 `tests/test_web.py` 两处预览答案断言按新口径改（其余不放宽）。

## Constitution Check

| 原则 | 本 feature 如何满足 |
|---|---|
| I Test-First | 先写 `tests/test_answer_key.py` 并改造 `tests/test_web.py` 两处断言；实现前必红，提交分 `test:` 与 `feat:` 两 commit |
| II 打印精度 | 不改既有学生卷版式与 `Layout` 默认值；答案文件只用段落复用既有参数；PR 如实注明物理打印待产品主人补 |
| III 无证据不结论 | 口径全部写死在 spec；验收命令实际执行并贴输出；浏览器多文件下载未实测则如实说明 |
| IV 单人维护 | 零新增依赖；答案文件渲染集中一个入口，前端仅一个小本地 JS |
| V 规格先行 | 先改写 `specs/006-answer-key/` 三件套与 `docs/卷式规格.md` §8.1，再改代码 |

**Test-First gate**：实现前 `test_build_paper_carries_explanations_from_bank` 因缺
`explanation` 而红；预览答案测试因 `_preview_question` 不含答案字段而红；答案文件测试因缺
`render_answer_key` 而红；下载/一键/CLI 测试因路由/模板/开关缺失而红——均属功能未实现。

## Test Strategy

命令（写死）：

```bash
uv run pytest -q                          # 全量
uv run pytest -q tests/test_answer_key.py tests/test_web.py  # 本 feature 与既有 Web 回归
uv run ruff check . && uv run ruff format --check .
uv run teacher-tiku validate
uv run teacher-tiku check-docs
```

| 测试 | 断言 | 覆盖 |
|---|---|---|
| `test_build_paper_carries_explanations_from_bank` / `test_replace_question_carries_explanation` | 组卷/换题带出解析、删题保留、`schema_version=1` | US2 |
| `test_old_paper_json_without_explanation_still_loads` / `test_sample_paper_without_explanations_loads_and_renders_answer_file_lines_only` | 旧 JSON/样例卷兼容，答案文件只出答案行不丢题 | US2/US3 |
| `test_student_paper_contains_no_answers_or_answer_key_title` | 空白卷解包无答案标题/答案格式/解析文本、单分节、题数不变 | US3 |
| `test_answer_file_has_title_entries_order_and_no_student_only_elements` | 答案文件标题/顺序/逐题答案+解析；无表格/drawing/页眉/密封线/得分框/身份栏/作文格；页脚 PAGE、A4/页边距与 Layout 一致 | US3 |
| `test_answer_file_covers_all_approved_question_types` / `test_answer_file_renders_constructed_t12_and_t15` / `test_answer_file_omits_empty_explanation_without_dropping_question` / `test_answer_file_is_deterministic` | 题型覆盖、T12/T15 构造、空解析、纯函数确定性 | US3 |
| `test_preview_shows_answers_for_all_question_types` | 期中卷预览：选择题保留原空括号+正确选项高亮与答案块；T2/T3 多空按序配对且答案不加「答案」标签；T7/简答/阅读/习作答案可见；提示文案与答案样式类；无 `FORBIDDEN_TERMS`/绝对路径/外链/iframe/PDF；GET 预览不生成 docx | US1 |
| `test_preview_sample_paper_shows_answers_and_new_notice`（并改造 `tests/test_web.py` 两处旧断言） | 样例卷预览「春天」可见；预览 fixture「绿毯」「示例答案」可见；既有其他断言保持 | US1 |
| `test_preview_answers_sync_after_delete_and_replace_htmx` | 删题/换一题后整页与 HTMX 片段答案/题号同步更新 | US1 |
| `test_web_paper_and_answer_downloads_are_separate_files` | 两个路由各自返回空白卷/答案文件，UTF-8 文件名 `-空白试卷.docx` / `-参考答案与解析.docx`，内容正确互不串；预览/历史页含 `data-download-both`、两个 URL、两个单独下载回退链接与 `/static/download-both.js` | US3 |
| `test_web_edits_refresh_both_files_without_cross_cache` | 删题/换题后两份缓存删除并重建，答案与题号跟 JSON 同步，空白卷仍无答案 | US3 |
| `test_cli_render_paper_default_student_only_and_answer_key_out_both` | `--help` 列出 `--answer-key-out`；默认只写空白卷；带路径同时写答案文件且空白卷仍无答案 | US3 |

## Project Structure

```text
specs/006-answer-key/{spec.md,plan.md,tasks.md}
src/teacher_tiku/
├── models/paper.py                # Question.explanation 默认空串
├── assembly/{paper.py,editing.py} # 带出/保留 explanation
├── render/docx.py                 # render_paper 空白卷；render_answer_key 独立答案文件
├── web/app.py                     # 预览答案模型；/answer-docx；双缓存
├── web/templates/{base.html,_preview_content.html,_paper_text.html,papers.html}
├── web/static/{download-both.js,app.css}
└── cli/main.py                    # render-paper --answer-key-out
tests/test_answer_key.py           # 先于实现（RED）；另有 tests/test_web.py 两处口径同步
docs/卷式规格.md §8.1、docs/adr/0001-*、README.md
```

## Complexity Tracking

无违反项。
