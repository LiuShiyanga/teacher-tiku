# Implementation Plan: 版式补齐（004）

**Branch**: `004-paper-layout` | **Date**: 2026-12-14 | **Spec**: [spec.md](./spec.md)

## Summary

`Paper` 增加材料承载与 `material_id` 关联；组卷把 `data/` 里的材料正文搬进 `Paper`；
渲染层新增「材料正文」「作文格」「卷头得分框」三块版式，并让 `.docx` 字节可复现
（固定 zip 条目时间戳，两次渲染 sha256 相同）。

## 技术决定

1. **材料承载：`PaperSection.materials` + `Question.material_id`（两者都要，不是二选一）**
   - 正文只存一份：`PaperSection.materials: list[PaperMaterial]`（`id` / `title` / `body`），
     渲染时按 `material_id` 查表，保证同一材料多题只印一次，也避免 JSON 里重复整段正文；
   - 关联用 `Question.material_id`：与题库模型（ADR 0002 `Question.material_id`）同构，
     组卷不需要另造「材料→题目」映射表；
   - `PaperSection` 模型校验：`material_id` 必须在本部分 `materials` 里（悬空直接报错），
     材料 id 不重复。未引用的材料不报错（渲染时自然不输出）。
2. **作文格参数写 `render/layout.py` 常量**（`Layout` 字段），不写数据文件：
   `docs/卷式规格.md` §7.5 是唯一来源，这些是版式常量、不是业务规则；放 `Layout` 便于
   `render_paper(..., layout=...)` 覆盖，也避免新增第二份 YAML 事实来源。
3. **`render/` 之外不碰 OOXML**：`Paper` 只加纯数据字段；渲染细节全在 `render/`。
4. **确定性**：python-docx 的 zip 写入用当前时间做条目时间戳，直接 `save()` 两次字节不同。
   渲染入口改为「先存到内存，再用固定 `ZipInfo(date_time=(1980,1,1))` 重写 zip」，用 sha256 断言。

## 规格口径（与 issue 正文的出入，先记录、不改规格）

- 材料正文字号：issue 正文写「宋体 10.5pt」，`docs/卷式规格.md` §6「阅读材料正文」是
  **宋体 12pt / 固定 22pt**。硬约束「不改规格结论」，因此**按 §6 实现 12pt**，
  在 issue 里指出这处出入（§6 同时规定 10.5pt 只用于表格文字与拼音/密封线）。
- 得分框：issue 正文要求表格（题号/得分/阅卷人），§2 只写「`得分：` + 2.5cm 横线」。
  本 feature 按 issue 的**表格**实现（期中期初期中/期末默认开），并在 issue 里指出
  §2 需要补一次规格；实现前已把冲突写在这里，不擅改 `docs/`。
- 密封线：§2 要求页面最左侧每页竖排（0.8cm，左页边距 2.8cm），§7 又禁止文本框/浮动对象。
  产品主人 2026-12-14 定下「文本框唯一例外」方案（LSYE-38），已实现，例外写进 §7。

## 本轮定稿口径（LSYE-38，产品主人 2026-12-14 答复「按照你的建议来」）

1. **密封线 = 文本框唯一例外**：允许用**锚定到页面**的文本框（无边框、无填充、`vert270`
   竖排）实现页面最左侧 0.8cm 密封线，挂在**页眉**段落上，所以每页都有且只有 1 条。这是
   全仓**唯一**允许的浮动对象，其它场景仍禁止文本框/形状。例外写进 `docs/卷式规格.md` §7，
   实现方式写进 §2。实测：开/关密封线的页面尺寸、页边距、每张表列宽总和逐项相同
   （版心仍 17.0cm = 9638 twips），密封带落在左页边距内，不挤窄正文。
2. **T13 单项分值区间暂定 2–12**：第七单元还有两道「1 题 = 1 篇」的旧粒度 T13（12 / 10 分），
   区间要同时容纳新旧粒度；**等第七单元阅读题按篇拆成小题后，收回 2–4**（写进 §5.2）。
3. **作文格定稿 460 格（20 列 × 23 行）**：25 行会把格子挤到下一页、题干与格分页，所以取
   23 行（写进 §7.5）；将来要更多格另开「续页作文格」issue，不在本规格里扩。

不新建 ADR：这不是换栈，是版式口径定稿。

## Constitution Check

| 原则 | 本 feature 如何满足 |
|---|---|
| I Test-First | T001/T002 先写 `tests/test_paper_layout.py`（红）；实现前必红，PR 贴红/绿输出 |
| II 打印精度 | 只交结构断言与 `.docx`；不写「Word/WPS 已验收」，打印由产品主人按 ADR 0001 §8.3 做 |
| III 无证据不结论 | 规格冲突写在 issue；密封线标「未完成」而不是「已支持」 |
| IV 单人维护 | 零新增依赖；版式参数集中 `Layout`，不引模板引擎/新库 |
| V 规格先行 | spec/plan/tasks 在本 feature 目录；`docs/卷式规格.md` 未改 |

**Test-First gate**：第一条测试 `tests/test_paper_layout.py::test_render_emits_material_body_once`，
实现前因 `PaperSection` 没有 `materials` 字段（`ValidationError` / `AttributeError`）而红。

## Test Strategy

命令（写死）：

```bash
uv run pytest -q                          # 全量
uv run pytest -q tests/test_paper_layout.py  # 本 feature
uv run ruff check .
```

| 测试 | 断言 | 覆盖 |
|---|---|---|
| `test_render_emits_material_body_once` | 同材料两道小题，正文只出现 1 次且在第一题前 | US1 |
| `test_material_paragraphs_keep_with_question` | 材料段落 `keepNext`、首行缩进 2 字符、固定 22pt、宋体 eastAsia | US1 |
| `test_build_paper_fills_materials_from_bank` | 真实题库（副本里 4 道阅读/习作题 approved）→ `Paper` 带 3 份材料正文 | US1 |
| `test_section_rejects_dangling_material_id` | 悬空 `material_id` 直接 `ValidationError` | US1 |
| `test_essay_grid_is_20_by_19_with_cant_split` | 19×20、每行 `cantSplit`、0.8cm 固定行高等 | US2 |
| `test_essay_prompt_is_kept_with_grid` | 题干 `keepNext`、题干在格子之前 | US2 |
| `test_score_box_lists_sections` | 卷头表格含题号/得分/阅卷人和各部分序号 | US3 |
| `test_two_renders_have_identical_sha256` | 同一 `Paper` 两次渲染 sha256 相同 | 硬约束 |
| `test_midterm_renders_one_seal_box_used_by_every_page` | 唯一 default 页眉里只有 1 个页面锚定文本框，正文 0 个浮动对象 | LSYE-38 |
| `test_every_rendered_page_carries_the_seal_line` | LibreOffice 转 PDF 后逐页数：页数 == 密封线出现次数，每页 1 次（无工具时 skip） | LSYE-38 |
| `test_seal_line_sits_in_the_left_band_on_every_page` | PDF 字块坐标：密封线在左侧 0.8cm 带内且竖排（无工具时 skip） | LSYE-38 |
| `test_no_drawing_object_outside_the_seal_line` | 整包只 1 处 `w:drawing`；源码里只 `ooxml.py` 拼它 | LSYE-38 |
| `test_seal_line_does_not_change_body_geometry` | 开/关密封线的页面尺寸、页边距、表列宽、块数全等 | LSYE-38 |

`docs_consistency` 不覆盖 `Paper`（只校验题库模型），本 feature 不动 ADR 0002 字段块。

## Project Structure

```text
specs/004-paper-layout/{spec.md,plan.md,tasks.md}
src/teacher_tiku/
├── models/paper.py        # PaperMaterial + PaperSection.materials + Question.material_id
├── assembly/paper.py      # 组卷填材料（只读 repo.materials，不改题库）
├── render/layout.py       # 材料/作文格/得分框参数（照 §6/§7.5/§2）
├── render/docx.py         # 材料段、作文格、得分框、确定性 zip
└── render/ooxml.py        # 需要时补 keepNext/行高小工具
tests/test_paper_layout.py # 先于实现存在（T001/T002）
tests/test_seal_line.py     # LSYE-38：密封线文本框（唯一例外）与三项口径
```

**Structure Decision**：版式全部留在 `render/`；`models/paper.py` 只加纯数据；
不新增数据文件、不新增依赖。

## Complexity Tracking

无违反项。
