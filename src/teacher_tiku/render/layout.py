"""排版参数（单位：厘米 / 磅）。

口径以 `docs/卷式规格.md` 为准：§1 页面与版心、§6 排版参数总表、§8 页脚。
LSYE-70 按卷式规格对齐页边距/页脚距边界、主标题与副标题/部分标题/正文的字体字号
（宋体、18/12/15/12pt）与固定行距；物理打印仍按 ADR 0001 §8.3 人工验收。

注意：ADR 0001 §8.3 原写「正文/标题/拼音分别用楷体/黑体/宋体」，与卷式规格 §6
的「宋体」口径冲突；按产品主人 2026-12-25 确认已统一为宋体，并同步 ADR 0001 §8.3
（LSYE-70）。改这里不影响数据结构。
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Layout:
    """一份试卷的排版参数；渲染器只读它，不读业务规则。"""

    # 纸张与页边距（卷式规格 §1：A4，上 2.2 / 下 2.0 / 左右 2.0 cm；页脚距边界 1.5cm）
    page_width_cm: float = 21.0
    page_height_cm: float = 29.7
    margin_top_cm: float = 2.2
    margin_bottom_cm: float = 2.0
    margin_left_cm: float = 2.0
    margin_right_cm: float = 2.0
    footer_distance_cm: float = 1.5

    # 字号（卷式规格 §6：主标题 18pt、副标题 12pt、部分标题 15pt、大题标题 14pt、题干 12pt）
    title_size_pt: float = 18.0
    subtitle_size_pt: float = 12.0
    section_size_pt: float = 15.0
    block_size_pt: float = 14.0
    instruction_size_pt: float = 10.5
    question_size_pt: float = 12.0
    notice_size_pt: float = 9.0
    footer_size_pt: float = 9.0
    # 拼音字号：卷式规格 §6（LSYE-37 由 10.5pt 改为 12pt）。逐字一格后每个音节独占
    # 1.5cm 的拼音格，实测最长音节 zhuāng/zhuàng 在 12pt 宋体下约 1.27cm < 1.5cm，
    # 不再折行；LSYE-36 的「折行」是整词拼音挤在一列里的旧版式导致的。
    pinyin_size_pt: float = 12.0
    # 拼音行固定行高：卷式规格 §6「拼音行不得小于 14pt」，再小会切掉声调/字身。
    pinyin_line_pt: float = 14.0

    # 大段间距与固定行距（卷式规格 §6：主标题固定 26pt、副标题固定 22pt、
    # 部分标题固定 24pt、段前 12pt / 段后 6pt；大题标题固定 24pt、段前 6pt 段后 3pt）
    section_space_before_pt: float = 12.0
    section_space_after_pt: float = 6.0
    block_space_before_pt: float = 6.0
    block_space_after_pt: float = 3.0
    title_line_pt: float = 26.0
    title_space_after_pt: float = 6.0
    subtitle_line_pt: float = 22.0
    subtitle_space_after_pt: float = 10.0
    section_line_pt: float = 24.0
    block_line_pt: float = 24.0
    # LSYE-48（2026-12-15 产品主人要求）：题与题之间太挤，题干段前 3pt → 8pt、
    # 作答区段后 6pt → 8pt。作答区是表格（表格没有段落 w:after），渲染时把「作答区段后」
    # 叠加到下一题题干的 w:before 上：上一题有作答区时净间距 8 + 8 = 16pt（原实现只在
    # 3pt / 6pt 里二选一作下一题段前，实距仅 6pt）；无作答区或材料后的第一题只用 8pt。
    question_space_before_pt: float = 8.0
    answer_space_after_pt: float = 8.0
    # LSYE-49（2026-12-15 产品主人要求）：每题的题干与作答区之间空隙稍微小一点。
    # 题干段落固定行距 20pt（w:line="400" w:lineRule="exact"），不再继承 Normal 的
    # 1.5 倍行距（约 23.4pt）：行盒收紧约 3.4pt（≈1.2mm）。只改题干，选项/材料/卷头不动。
    question_line_pt: float = 20.0

    # 田字格：整格 1.5cm、2×2 分格（ADR 0001 §8.2 实测 14.94×15.08mm）
    tianzi_cell_cm: float = 0.75
    # 一行最多几个田字格（卷式规格 §7.2：一行最多 8 格 = 12cm，留出题干宽度）
    tianzi_max_per_row: int = 8

    # 四线三格：4 行等高、3 段等距（ADR 0001 §8.2 的 0.40cm 规格）
    pinyin_row_cm: float = 0.40
    pinyin_width_cm: float = 8.0

    # 答题横线：单行表格下边框，行高即答题间距（ADR 0001 §8.1 R6）
    answer_line_cm: float = 0.9

    # 阅读材料（卷式规格 §6「阅读材料正文」「材料小标题」）：
    # 宋体 12pt、两端对齐、首行缩进 2 字符、固定行距 22pt；标题加粗，段前 4pt / 段后 2pt。
    material_body_size_pt: float = 12.0
    material_title_size_pt: float = 12.0
    material_line_pt: float = 22.0
    # 材料小标题段前 LSYE-48 由 4pt 调为 8pt（与题干段前一致，新材料前也留出呼吸感）；
    # 段后与其他段距不动，避免全篇段距放大导致页数失控。
    material_title_space_before_pt: float = 8.0
    material_title_space_after_pt: float = 2.0

    # 作文格（卷式规格 §7.5）：单格 0.8cm、20 列、0.5pt 全边框；
    # 格上方留 2 行（48pt）写题目。0.5pt = 4 eighth-pt。
    # LSYE-36：19 行只有 380 格，写不下「不少于 450 字」。取 23 行 × 20 列 = 460 格
    # （≥450）：23 × 0.8 = 18.4cm，加上题干与 2 行题目留白（48pt）仍能同页排下；
    # 25 行（20cm）实测会把作文格挤到下一页，违反「题干与格同页」。
    essay_cell_cm: float = 0.8
    essay_columns: int = 20
    essay_rows: int = 23
    essay_title_lines: int = 2
    essay_title_line_pt: float = 24.0
    essay_line_eighth_pt: int = 4

    # 卷头得分框（卷式规格 §2 / §9）：期中、期末默认开；表格（题号/得分/阅卷人）。
    show_score_box: bool = True
    score_box_label_cm: float = 1.6
    score_box_column_cm: float = 1.5
    score_box_row_cm: float = 0.6
    score_box_line_eighth_pt: int = 4

    # 一行并排放几道「小作答区」题（田字格 / 四线三格）。按 owner 2026-12-11 的排版要求：
    # 一行一题、整页空白不可接受；3 列是 A4 2cm 页边距下每格约 5.6cm 的暂定值。
    compact_columns: int = 3

    # 密封线（卷式规格 §2 块 4 / §7，LSYE-38 定稿）：全仓**唯一**允许的浮动对象——
    # 锚定到页面的文本框，无边框/无填充、文字竖排（vert270），放在页面最左侧 0.8cm
    # 密封带里，挂在页眉段落上，所以每页都有且只有 1 条。它不参与正文流动：左页边距与
    # 版心宽度一律按「无密封线」一列执行，不得因为密封线挤窄正文（本 issue 硬约束）。
    show_seal_line: bool = True
    seal_line_band_cm: float = 0.8
    # 卷式规格 §6：密封线竖排 10.5pt 宋体（字号只由 §2/§6 决定，不随正文放大）。
    seal_line_size_pt: float = 10.5
    # 「学校/班级/姓名/学号」各配的 1.5cm 直线：10.5pt 全角字约 0.37cm，4 个全角空格
    # 下划线 ≈ 1.48cm。写死提示语，不得掺题库数据（AGENTS.md 硬规则 2 的延伸）。
    seal_line_labels: tuple[str, ...] = ("学校", "班级", "姓名", "学号")
    seal_line_blank_chars: int = 4
    seal_line_notice: str = "密封线内不要答题"

    # 中文字体（卷式规格 §6：标题/正文/拼音均为宋体；西文与数字用 Times New Roman）。
    # ADR 0001 §8.3 已由产品主人 2026-12-25 确认并同步为同一口径（LSYE-70）。
    # `*_latin` 只影响西文/数字字形；中文必须靠 w:rFonts/@w:eastAsia，否则回退。
    font_title: str = "宋体"
    font_title_latin: str = "Times New Roman"
    font_body: str = "宋体"
    font_body_latin: str = "Times New Roman"
    font_pinyin: str = "宋体"
    font_pinyin_latin: str = "Times New Roman"

    @property
    def content_width_cm(self) -> float:
        return self.page_width_cm - self.margin_left_cm - self.margin_right_cm

    @property
    def seal_line_height_cm(self) -> float:
        """密封线高度：从版心顶部起、到版心底止（卷式规格 §2 块 4），与正文同高。"""
        return self.page_height_cm - self.margin_top_cm - self.margin_bottom_cm


# 默认排版参数：按 `docs/卷式规格.md` §1/§6/§8；物理打印仍由 ADR 0001 §8.3 人工验收。
DEFAULT_LAYOUT = Layout()
