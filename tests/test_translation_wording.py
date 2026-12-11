"""钉住「巍巍乎若太山」的译法（LSYE-25，接 LSYE-19 的 051 修法）。

教材通行译法是「像巍巍的泰山一样高峻」；「高亢激越」是错译（把「巍巍」讲成了
声音高亢）。005 的解析、051 的答案都必须用通行译法，防止回退。

为什么不是「整个题库不许出现『高亢激越』这四个字」：051 的解析里有一句
「不是『高亢激越』」——那是**引用错译来否定它**，是正确内容，本轮不动它。
所以判据是「『高亢激越』不得用于正面解释」，只允许出现在否定语里。
这不叫放宽：任何拿它正面解释「巍巍乎」的题，包括将来新生成的题，都会被这条拦下。
"""

from __future__ import annotations

WRONG_GLOSS = "高亢激越"
RIGHT_GLOSS = "像巍巍的泰山一样高峻"
# 这些词出现在「高亢激越」前面若干字内，说明是在否定它、不是拿它当译法。
NEGATIONS = ("不是", "并非", "而不是", "不能译成", "不能译作", "不译作")


def _affirmative_uses(text: str) -> list[str]:
    """返回 text 里把「高亢激越」当正面说法用的片段（带上下文，报错时能看懂）。"""
    hits: list[str] = []
    start = 0
    while (at := text.find(WRONG_GLOSS, start)) != -1:
        prefix = text[max(0, at - 12) : at]
        if not any(negation in prefix for negation in NEGATIONS):
            hits.append(text[max(0, at - 30) : at + len(WRONG_GLOSS) + 30])
        start = at + len(WRONG_GLOSS)
    return hits


def test_no_question_explains_weihui_as_high_and_intense(repo):
    """「巍巍乎」是形容高大，不是「高亢激越」；整库只许在否定语里提这四个字。"""
    offenders: list[str] = []
    for question in repo.questions():
        for field_name in ("explanation", "answer"):
            for snippet in _affirmative_uses(getattr(question, field_name) or ""):
                offenders.append(f"{question.id}.{field_name}: …{snippet}…")
    assert not offenders, "「高亢激越」不是「巍巍乎」的译法，只能出现在否定语里：\n" + "\n".join(
        offenders
    )


def test_005_explanation_uses_the_textbook_gloss(repo):
    """005 是已审题（approved）：解析改措辞，不再说成「高亢激越」。"""
    question = repo.by_id("g6v1u7-005").question
    assert RIGHT_GLOSS in question.explanation, "005 解析要用「像巍巍的泰山一样高峻」"
    assert "高亢" not in (question.explanation or ""), "005 解析里不该再出现「高亢激越」"


def test_051_answer_uses_the_textbook_gloss(repo):
    """把上一轮 051 的修法也钉住，防回退（LSYE-19）。"""
    question = repo.by_id("g6v1u7-051").question
    assert RIGHT_GLOSS in question.answer
