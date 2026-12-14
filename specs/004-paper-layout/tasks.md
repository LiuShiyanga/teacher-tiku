# Tasks: 版式补齐（004）

**Input**: `specs/004-paper-layout/spec.md`、`plan.md`

**Prerequisites**: plan.md ✅、spec.md ✅

**Tests**: MANDATORY — constitution 原则 I。每个用户故事的第一组任务都是「写失败的测试」。

**Organization**: US1 = 材料进卷面（P0），US2 = 作文格（P1），US3 = 得分框（P2）。

## Phase 1：测试先行（RED）— MANDATORY

- [x] T001 [P] [US1] 写 US1 失败测试 `tests/test_paper_layout.py`：材料只印一次、
  段落 `keepNext`/首行缩进/固定行距/宋体、组卷填材料、悬空 `material_id` 报错。
  - 验证：`pytest -q tests/test_paper_layout.py` → 红（`PaperSection` 无 `materials`）。
- [x] T002 [P] [US2/US3] 写 US2/US3 失败测试：作文格 19×20 + `cantSplit` + 题干同页、
  卷头得分框表格、两次渲染 sha256 一致。

> 没有这一步的 PR 视为未完成。

## Phase 2：US1 实现（GREEN）

- [x] T003 [US1] `models/paper.py`：`PaperMaterial` + `PaperSection.materials` +
  `Question.material_id` + 悬空/重复材料校验
- [x] T004 [US1] `assembly/paper.py`：组卷时按题取 `repo.materials`，正文只填一份
- [x] T005 [US1] `render/layout.py` + `render/docx.py`：材料标题/正文段落（§6 参数）、
  只印一次、`keepNext` 与第一道小题同页
- [x] T006 [US1] `render/docx.py`：确定性 zip（固定条目时间戳），sha256 可复现

## Phase 3：US2 实现（GREEN）

- [x] T007 [US2] `render/docx.py`：作文格 20×19（§7.5）、`cantSplit`、
  题干 `keepNext` 连到格子、整块换页不切断

## Phase 4：US3 实现（GREEN）

- [x] T008 [US3] `render/docx.py`：卷头得分框表格（题号/得分/阅卷人，期中/期末默认开）
- [ ] T009 [US3] 密封线：**未完成**（需要在规格里定「页眉竖排表格 vs 文本框」），
  issue 里明确标注，不写「已支持」

## Phase 5：验收

- [x] T010 `pytest -q` 全绿、`ruff check .` 通过
- [x] T011 真实题库：`build-paper --grade 6 --volume 1 --exam midterm ...` →
  `render-paper` → 附 `.docx`；贴材料 XML 片段、作文格结构断言、sha256、`degraded_questions`
- [ ] T012 提 PR，CI 绿后停在 open，等产品主人在 Word/WPS 里验收

## Dependencies & Execution Order

T001/T002（红）→ T003 → T004 → T005 → T006 → T007 → T008；T009 只记录；
T010–T012 最后。

## Notes

- 材料正文 12pt / 固定 22pt 按 `docs/卷式规格.md` §6（issue 正文的 10.5pt 与规格冲突，
  已在 issue 指出，不改规格）。
- 得分框按 issue 的表格形态（§2 的「得分：+ 2.5cm 横线」待合并后补规格）。
- 不改 `data/`、`web/`、`specs/003-*`、`AGENTS.md`、`README.md`、`docs/卷式规格.md`。
