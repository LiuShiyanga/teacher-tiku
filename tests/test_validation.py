"""校验脚本必须抓住「缺答案、题型不在白名单、知识点悬空、字段缺失」这四类错，
并且指得出是哪一道题（LSYE-3 验收标准）。"""

from __future__ import annotations

from teacher_tiku.data.repository import load_repository
from teacher_tiku.data.validator import normalize_stem, validate_repository
from tests.test_helpers import mutate, unit7_file


def _rules(report) -> set[str]:
    return {issue.rule for issue in report.issues}


def _locations(report, rule: str) -> list[str]:
    return [issue.location for issue in report.issues if issue.rule == rule]


def test_missing_answer_is_an_error_pointing_at_the_question(data_copy):
    mutate(
        unit7_file(data_copy),
        "    answer: A\n    explanation: 「汤汤乎若流水」的「汤汤」读 shāng shāng",
        '    answer: ""\n    explanation: 「汤汤乎若流水」的「汤汤」读 shāng shāng',
    )
    report = validate_repository(load_repository(data_copy))
    assert not report.ok
    assert "answer.empty" in _rules(report)
    assert any("g6v1u7-004" in location for location in _locations(report, "answer.empty"))


def test_type_outside_whitelist_is_an_error(data_copy):
    mutate(
        unit7_file(data_copy),
        "    type_code: T5\n    knowledge_points: [pinyin-duoyin]",
        "    type_code: T99\n    knowledge_points: [pinyin-duoyin]",
    )
    report = validate_repository(load_repository(data_copy))
    assert "type.whitelist" in _rules(report)


def test_t17_is_rejected_because_v1_does_not_support_it(data_copy):
    mutate(
        unit7_file(data_copy),
        "    type_code: T6\n    knowledge_points: [idiom-usage]\n    stem: 把词语补充完整",
        "    type_code: T17\n    knowledge_points: [idiom-usage]\n    stem: 把词语补充完整",
    )
    report = validate_repository(load_repository(data_copy))
    messages = " ".join(issue.message for issue in report.errors)
    assert "V1 不支持" in messages


def test_dangling_knowledge_point_is_an_error(data_copy):
    mutate(
        unit7_file(data_copy),
        "    knowledge_points: [pinyin-tone, pinyin-duoyin, char-write]",
        "    knowledge_points: [no-such-point]",
    )
    report = validate_repository(load_repository(data_copy))
    assert "knowledge.undefined" in _rules(report)


def test_knowledge_point_not_attached_to_lesson_is_an_error(data_copy):
    mutate(
        unit7_file(data_copy),
        "    knowledge_points: [pinyin-tone, pinyin-duoyin, char-write]",
        "    knowledge_points: [writing-narrative]",
    )
    report = validate_repository(load_repository(data_copy))
    assert "knowledge.not-attached" in _rules(report)


def test_missing_field_is_reported_with_file_and_question(data_copy):
    mutate(
        unit7_file(data_copy),
        "    difficulty: easy\n    score: 2\n    source: own\n    review_status: approved\n    reviewed_by: 刘老师\n    reviewed_at: 2026-12-11\n    created_at: 2026-12-11\n\n  - id: g6v1u7-006",
        "    difficulty: easy\n    source: own\n    review_status: approved\n    reviewed_by: 刘老师\n    reviewed_at: 2026-12-11\n    created_at: 2026-12-11\n\n  - id: g6v1u7-006",
    )
    report = validate_repository(load_repository(data_copy))
    assert not report.ok
    messages = " ".join(issue.message for issue in report.errors)
    assert "score" in messages


def test_choice_answer_must_hit_an_option(data_copy):
    mutate(
        unit7_file(data_copy),
        "    answer: B\n    explanation: 「然之」是意动用法",
        "    answer: E\n    explanation: 「然之」是意动用法",
    )
    report = validate_repository(load_repository(data_copy))
    assert "choice.answer-out-of-range" in _rules(report)


def test_duplicate_options_are_an_error(data_copy):
    mutate(
        unit7_file(data_copy),
        "      - 如果\n      - 你",
        "      - 如果\n      - 如果",
    )
    report = validate_repository(load_repository(data_copy))
    assert "choice.duplicate" in _rules(report)


def test_dictation_answer_must_match_fixed_text(data_copy):
    mutate(
        unit7_file(data_copy),
        "    answer: 巍巍乎若太山",
        "    answer: 巍巍乎若泰山",
    )
    report = validate_repository(load_repository(data_copy))
    assert "dictation.mismatch" in _rules(report)
    assert not report.ok


def test_score_must_be_inside_type_range(data_copy):
    mutate(
        unit7_file(data_copy),
        "    difficulty: medium\n    score: 2\n    source: own\n    review_status: approved\n    reviewed_by: 刘老师\n    reviewed_at: 2026-12-11\n    created_at: 2026-12-11\n\n  - id: g6v1u7-005",
        "    difficulty: medium\n    score: 9\n    source: own\n    review_status: approved\n    reviewed_by: 刘老师\n    reviewed_at: 2026-12-11\n    created_at: 2026-12-11\n\n  - id: g6v1u7-005",
    )
    report = validate_repository(load_repository(data_copy))
    assert "score.range" in _rules(report)


def test_pinyin_mismatch_is_a_warning_not_an_error(data_copy):
    """拼音判不准：`pypinyin` 与标注不一致只警告，不阻断整库校验。"""
    mutate(
        unit7_file(data_copy),
        "pinyin_hints: [qín xián, wēi wēi",
        "pinyin_hints: [qín xiǎn, wēi wēi",
    )
    report = validate_repository(load_repository(data_copy))
    assert "pinyin.mismatch" in _rules(report)
    assert report.ok
    assert report.warnings


def test_whitelisted_heteronym_passes(data_copy):
    """汤汤/shāng shāng 与 pypinyin 默认读音不同，但白名单登记后不该告警。"""
    report = validate_repository(load_repository(data_copy))
    messages = " ".join(issue.message for issue in report.warnings)
    assert "汤汤" not in messages


def test_generated_question_without_provenance_is_an_error(data_copy):
    mutate(
        unit7_file(data_copy),
        "    source: generated\n    review_status: approved\n    generated_by:\n      model: deepseek-v4\n      prompt_version: qbank-v1\n    generated_at: 2026-12-11T09:30:00",
        "    source: generated\n    review_status: approved\n    generated_at: 2026-12-11T09:30:00",
    )
    report = validate_repository(load_repository(data_copy))
    assert "source.generated-by-missing" in _rules(report)


def test_rejected_question_needs_a_reason(data_copy):
    mutate(
        unit7_file(data_copy),
        "    review_note: 仿写题答案是开放性的，只给一个示例会让阅卷误判；等评审给出「开放题答案写法」的统一约定后重写。",
        '    review_note: ""',
    )
    report = validate_repository(load_repository(data_copy))
    assert "review.rejected-without-note" in _rules(report)


def test_blanks_must_match_answer(data_copy):
    mutate(
        unit7_file(data_copy),
        "    answer: 谱写；清幽；恬静；陶醉；苏醒；蜡烛",
        "    answer: 谱写；清幽；恬静；陶醉；苏醒",
    )
    report = validate_repository(load_repository(data_copy))
    assert "blanks.mismatch" in _rules(report)


def test_duplicate_ids_across_files_are_caught(data_copy):
    extra = data_copy / "questions" / "grade-6-vol-1" / "unit-8.yaml"
    extra.write_text(
        "schema_version: 1\ngrade: 6\nvolume: 1\nunit: 8\nquestions: []\n",
        encoding="utf-8",
    )
    # 把 unit-7 的题复制到 unit-8 文件里 → 文件头不一致 + id 重复
    text = unit7_file(data_copy).read_text(encoding="utf-8")
    body = text.split("questions:", 1)[1]
    extra.write_text(
        f"schema_version: 1\ngrade: 6\nvolume: 1\nunit: 8\nquestions:{body}",
        encoding="utf-8",
    )
    report = validate_repository(load_repository(data_copy))
    assert "id.duplicate" in _rules(report)


# ---- 生成题去重（LSYE-17）--------------------------------------------------
# 规则：同（册 / 单元 / 课文 / 题型）下，生成题不得与任何题同题干；只差标点/空格也算。
# 只约束 generated：既有题不改字段，历史重复不追溯。

_EXISTING_T6_STEM = (
    "把词语补充完整：伯牙与锺子期的故事后来演变成一个成语「　　　　」，"
    "用来比喻知音难觅或乐曲高妙。"
)
_DRAFT_T6_STEM = (
    "选择恰当的词语填空：《月光曲》的旋律优美动人，听完之后，"
    "那乐声仿佛还在耳边回响，真可谓「　　　　」。"
)


def test_generated_question_with_duplicate_stem_is_an_error(data_copy):
    mutate(
        unit7_file(data_copy),
        f"    stem: {_DRAFT_T6_STEM}",
        f"    stem: {_EXISTING_T6_STEM}",
    )
    report = validate_repository(load_repository(data_copy))
    assert "stem.duplicate" in _rules(report)
    assert any("g6v1u7-013" in location for location in _locations(report, "stem.duplicate"))


def test_near_duplicate_stem_differing_only_in_spaces_and_punctuation_is_an_error(data_copy):
    near_duplicate = "把词语 补充完整：伯牙与锺子期的故事后来演变成一个成语「　　　　」 ，用来比喻知音难觅或乐曲高妙"
    mutate(
        unit7_file(data_copy),
        f"    stem: {_DRAFT_T6_STEM}",
        f"    stem: {near_duplicate}",
    )
    report = validate_repository(load_repository(data_copy))
    assert "stem.duplicate" in _rules(report)


def test_duplicate_stem_in_a_different_lesson_is_not_flagged(data_copy):
    """去重按课文分组：别的课文用同一句题干不算重复（本题只测去重规则）。"""
    draft_block = (
        "  - id: g6v1u7-013\n    grade: 6\n    volume: 1\n    unit: 7\n"
        "    lesson: 语文园地七\n    paper_types: [final]\n"
        f"    type_code: T6\n    knowledge_points: [idiom-usage]\n    stem: {_DRAFT_T6_STEM}"
    )
    other_lesson_block = (
        "  - id: g6v1u7-013\n    grade: 6\n    volume: 1\n    unit: 7\n"
        "    lesson: 京剧趣谈\n    paper_types: [final]\n"
        f"    type_code: T6\n    knowledge_points: [idiom-usage]\n    stem: {_EXISTING_T6_STEM}"
    )
    mutate(unit7_file(data_copy), draft_block, other_lesson_block)

    report = validate_repository(load_repository(data_copy))
    assert "stem.duplicate" not in _rules(report)


def test_wenyan_translation_uses_the_textbook_gloss(repo):
    """051 的「巍巍乎」译法（LSYE-19）：教材通行译法是「像巍巍的泰山一样高峻」，
    不是「高亢激越」；解析也要说清「巍巍乎」是形容高大、「善哉」是赞叹。"""
    question = repo.by_id("g6v1u7-051").question
    assert "高亢" not in question.answer, "「巍巍乎」不是「高亢激越」"
    assert "巍巍的泰山" in question.answer
    assert "高峻" in question.answer
    assert "形容高大" in question.explanation
    assert "赞叹" in question.explanation


def test_material_question_with_reading_prefix_is_an_error(data_copy):
    """带 material_id 的题，题干不得再以「阅读《」开头重复材料来源（LSYE-46）。"""
    mutate(
        unit7_file(data_copy),
        "    stem: 选择恰当的词语填空：《月光曲》的旋律优美动人，听完之后，那乐声仿佛还在耳边回响，真可谓「　　　　」。",
        "    material_id: m-g6v1u7-001\n"
        "    stem: 阅读《伯牙鼓琴》节选，作者看到了哪些景物？",
    )
    report = validate_repository(load_repository(data_copy))
    assert "stem.reading_prefix" in _rules(report)
    assert any(
        "g6v1u7-013" in location
        for location in _locations(report, "stem.reading_prefix")
    )


def test_material_question_with_repeated_material_prompt_is_an_error(data_copy):
    """即使不以「阅读《」开头，题干里塞「节选，完成练习」这类提示也算重复。"""
    mutate(
        unit7_file(data_copy),
        "    stem: 选择恰当的词语填空：《月光曲》的旋律优美动人，听完之后，那乐声仿佛还在耳边回响，真可谓「　　　　」。",
        "    material_id: m-g6v1u7-001\n"
        "    stem: 作者看到了哪些景物？节选，完成练习。",
    )
    report = validate_repository(load_repository(data_copy))
    assert "stem.reading_prefix" in _rules(report)
    assert any(
        "g6v1u7-013" in location
        for location in _locations(report, "stem.reading_prefix")
    )


def test_repository_has_no_reading_prefix_errors(repo):
    report = validate_repository(repo)
    assert [
        issue.location for issue in report.issues if issue.rule == "stem.reading_prefix"
    ] == []
    # 第七单元两道 own 历史题（020/021）按硬约束不改，规则不追溯人工审定旧题。
    assert all(
        "g6v1u7-020" not in issue.location and "g6v1u7-021" not in issue.location
        for issue in report.issues
        if issue.rule == "stem.reading_prefix"
    )


def test_existing_question_stems_are_unique_after_the_duplicate_fix(repo):
    """014/015 的同句提示已改成各自唯一（LSYE-19）：既有题不再有历史重复可追溯。

    规则仍只约束 generated 题（既有题的人工审定字段不改），但既有题本身现在也必须唯一；
    把 015 的题干改回「善哉乎鼓琴」那句，这条断言就会变红。
    """
    report = validate_repository(repo)
    assert [issue for issue in report.issues if issue.rule == "stem.duplicate"] == []

    existing = [
        question
        for question in repo.questions()
        if question.lesson == "文言文二则" and question.type_code == "T7"
    ]
    stems = [normalize_stem(question.stem) for question in existing]
    assert stems, "该分组没有题，说明测试取数口径错了"
    assert len(stems) == len(set(stems)), "既有题的题干必须唯一（LSYE-19 修完后不应再出现同题干）"
