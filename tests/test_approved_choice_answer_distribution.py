"""已审选择题答案去偏·第 1–4 单元的验收护栏（LSYE-57）。

范围按字段判定：第 1–4 单元里 `review_status == "approved"`、有 `options`、
且 `answer` 为单个 A–D 字母的题（当前共 54 道，全部是 T4/T5）。

验收口径：
1. 每个单元 A/B/C/D 四个字母都出现，且最大字母计数 − 最小字母计数 ≤ 1；
2. 四个单元合计 54 道，A/B/C/D 四个字母都出现，且最大最小差 ≤ 1；
3. 打散只调整 `options` 顺序与 `answer` 字母：改后 `answer` 指向的选项文本
   必须与改前正确选项文本完全一致（快照见下）；
4. 解析里引用了旧选项字母的地方同步改成新字母（快照见下）。

改动任何 YAML 前本文件先红；重排第 1–4 单元的选择题选项后转绿。
"""

from __future__ import annotations

import re
from collections import Counter

import pytest

from teacher_tiku.models.enums import ReviewStatus

LETTERS = "ABCD"
UNITS = (1, 2, 3, 4)
EXPECTED_UNIT_COUNTS = {1: 12, 2: 12, 3: 15, 4: 15}
EXPECTED_TOTAL = 54
_EXPLANATION_LETTER_RE = re.compile(r"(?<![A-Za-z])([A-D])(?![A-Za-z])")

# 改前快照：每道目标题「正确选项文本」。重排后 answer 字母必须仍指向同一段文字。
EXPECTED_CORRECT_OPTION_TEXT = {
    "g6v1u1-011": "将要",
    "g6v1u1-012": "蒙古族和汉族人民情谊深厚，不忍分别",
    "g6v1u1-013": "人生中解不开的愁怨和问题",
    "g6v1u1-014": "诗人自己（离家在外的游子）",
    "g6v1u1-015": "同「现」，出现",
    "g6v1u1-016": "花一年一年开放、凋谢",
    "g6v1u1-017": "准备，置办",
    "g6v1u1-018": "xuàn",
    "g6v1u1-019": "lěi",
    "g6v1u1-020": "bó",
    "g6v1u1-021": "xiàn",
    "g6v1u1-022": "yǐ nǐ",
    "g6v1u2-011": "说明五岭和乌蒙山实际上都很矮小，红军走起来毫不费力",
    "g6v1u2-012": "带头把敌人引上绝路，然后跳下悬崖",
    "g6v1u2-013": "五位壮士跳崖前喊出的「打倒日本帝国主义」「中国共产党万岁」的口号声",
    "g6v1u2-014": "升国旗、鸣礼炮",
    "g6v1u2-015": "掌声声势浩大，像排开高山、翻倒大海一样",
    "g6v1u2-016": "给后续部队照亮前进的路",
    "g6v1u2-017": "为国家危难献出生命，把死亡看作回家一样平常",
    "g6v1u2-018": "wēi yí",
    "g6v1u2-019": "jì",
    "g6v1u2-020": "zhān",
    "g6v1u2-021": "chōng jǐng",
    "g6v1u2-022": "地位低下",
    "g6v1u3-011": "独创一格，与众不同",
    "g6v1u3-012": "形容气派威严，令人敬畏",
    "g6v1u3-013": "说明老师也有一颗童心，使童年的快乐更完整",
    "g6v1u3-014": "谷子，泛指粮食",
    "g6v1u3-015": "地球之外是否有生命存在，是人类一直在探索的谜",
    "g6v1u3-016": "火星上发现了运河，可以证明火星上有生命存在",
    "g6v1u3-017": "紫禁城",
    "g6v1u3-018": "由南到北的空间顺序",
    "g6v1u3-019": "根据阅读目的选择恰当的阅读方法，与目的关系不大的内容可以略读或跳过",
    "g6v1u3-020": "zhà",
    "g6v1u3-021": "zhuō",
    "g6v1u3-022": "sù",
    "g6v1u3-023": "从高空坠落",
    "g6v1u3-024": "chù",
    "g6v1u3-025": "zhàn",
    "g6v1u4-011": "他在危急时刻镇定自若，是村民的主心骨",
    "g6v1u4-012": "点明老汉和小伙子是父子，使老汉的形象更加感人",
    "g6v1u4-013": "山洪来势凶猛，速度极快",
    "g6v1u4-014": "她担心丈夫会责怪她，又觉得非这样做不可，心里矛盾不安",
    "g6v1u4-015": "忍受艰难的生活，坚持过去",
    "g6v1u4-016": "她的三个儿子都死在战场上，她因此神志不清",
    "g6v1u4-017": "老兵的话让所有人受到震动，人们在沉默中体会到战争的残酷",
    "g6v1u4-018": "心里七上八下，安定不下来",
    "g6v1u4-019": "边读边想人物为什么这样做，留意故事发生的环境",
    "g6v1u4-020": "xiào",
    "g6v1u4-021": "níng",
    "g6v1u4-022": "quán",
    "g6v1u4-023": "lí",
    "g6v1u4-024": "chī",
    "g6v1u4-025": "yì",
}

# 改后快照：解析里出现的选项字母引用（旧字母已按选项重排映射为新字母）。
EXPECTED_EXPLANATION_LETTER_REFS = {
    "g6v1u2-011": list("C"),
    "g6v1u2-012": list("AC"),
    "g6v1u2-015": list("ACD"),
    "g6v1u2-016": list("ABC"),
    "g6v1u2-017": list("ABD"),
    "g6v1u3-015": list("ACD"),
    "g6v1u3-016": list("ABD"),
    "g6v1u4-011": list("ACD"),
}


def _is_approved_choice(question) -> bool:
    answer = question.answer.strip()
    return (
        question.review_status is ReviewStatus.APPROVED
        and bool(question.options)
        and re.fullmatch(r"[A-D]", answer) is not None
    )


def _approved_choices(repo, unit: int) -> list:
    return [
        item.question
        for item in repo.loaded
        if (item.question.grade, item.question.volume, item.question.unit)
        == (6, 1, unit)
        and _is_approved_choice(item.question)
    ]


def _all_approved_choices(repo) -> list:
    return [question for unit in UNITS for question in _approved_choices(repo, unit)]


def test_scope_matches_the_54_approved_choice_questions(repo):
    counts = {unit: len(_approved_choices(repo, unit)) for unit in UNITS}
    assert counts == EXPECTED_UNIT_COUNTS
    assert sum(counts.values()) == EXPECTED_TOTAL
    assert {question.id for question in _all_approved_choices(repo)} == set(
        EXPECTED_CORRECT_OPTION_TEXT
    )


@pytest.mark.parametrize("unit", UNITS)
def test_each_unit_approved_choice_answers_cover_all_letters_and_stay_balanced(
    repo, unit
):
    answers = [question.answer.strip() for question in _approved_choices(repo, unit)]
    counts = Counter(answers)
    assert set(counts) == set(LETTERS), (
        f"第 {unit} 单元答案字母没有覆盖 A–D：{dict(counts)}"
    )
    assert max(counts.values()) - min(counts.values()) <= 1, (
        f"第 {unit} 单元答案字母分布不均：{dict(counts)}"
    )


def test_all_four_units_total_approved_choice_answers_are_balanced(repo):
    answers = [question.answer.strip() for question in _all_approved_choices(repo)]
    counts = Counter(answers)
    assert len(answers) == EXPECTED_TOTAL
    assert set(counts) == set(LETTERS), f"合计答案字母没有覆盖 A–D：{dict(counts)}"
    assert max(counts.values()) - min(counts.values()) <= 1, (
        f"合计答案字母分布不均：{dict(counts)}"
    )


def test_answer_letter_points_to_the_same_correct_option_text(repo):
    for question_id, expected_text in EXPECTED_CORRECT_OPTION_TEXT.items():
        loaded = repo.by_id(question_id)
        assert loaded is not None, f"题库里找不到 {question_id}"
        question = loaded.question
        index = LETTERS.index(question.answer.strip())
        assert question.options[index] == expected_text, (
            f"{question_id} 的 answer={question.answer!r} 指向 "
            f"{question.options[index]!r}，改前正确选项是 {expected_text!r}"
        )


def test_explanation_option_letter_references_are_updated(repo):
    for question_id, expected_letters in EXPECTED_EXPLANATION_LETTER_REFS.items():
        loaded = repo.by_id(question_id)
        assert loaded is not None, f"题库里找不到 {question_id}"
        explanation = loaded.question.explanation or ""
        actual_letters = _EXPLANATION_LETTER_RE.findall(explanation)
        assert sorted(actual_letters) == sorted(expected_letters), (
            f"{question_id} 解析引用的选项字母应为 {expected_letters}，"
            f"实际 {actual_letters}：{explanation!r}"
        )
