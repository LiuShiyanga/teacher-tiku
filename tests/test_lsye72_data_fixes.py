"""LSYE-72 题库数据修正回归测试（LSYE-63 发现项 F5 / F6）。

- F5：T14 材料 `m-g6v1u3-001`《猫（节选）》恢复自然段分隔，题 `g6v1u3-036` /
  `g6v1u3-037` 的「第一自然段 / 第二自然段」才能在卷面上对应；只加换行，字词与
  标点不丢。
- F6：T16 习作 `g6v1u2-037` 的 `explanation` 删除过期说明「作文格排版尚未实现」。

这些断言在数据修正前应当失败（红），修正后转绿。
"""

from __future__ import annotations

# 统编版原文段落（只分段，不改字词与标点）。
CAT_PARAGRAPHS = (
    "猫的性格实在有些古怪。说它老实吧，它的确有时候很乖。它会找个暖和地方，"
    "成天睡大觉，无忧无虑。什么事也不过问。可是，赶到它决定要出去玩玩，就会走出"
    "一天一夜，任凭谁怎么呼唤，它也不肯回来。说它贪玩吧，的确是呀，要不怎么会"
    "一天一夜不回家呢？可是，及至它听到点老鼠的响动啊，它又多么尽职，闭息凝视，"
    "一连就是几个钟头，非把老鼠等出来不拉倒！",
    "它要是高兴，能比谁都温柔可亲：用身子蹭你的腿，把脖儿伸出来要求给抓痒，"
    "或是在你写稿子的时候，跳上桌来，在纸上踩印几朵小梅花。它还会丰富多腔地叫唤，"
    "长短不同，粗细各异，变化多端，力避单调。在不叫的时候，它还会咕噜咕噜地给"
    "自己解闷。这可都凭它的高兴。它若是不高兴啊，无论谁说多少好话，它一声也不出，"
    "连半个小梅花也不肯印在稿纸上！",
    "它倔强得很！是，猫的确是倔强。看吧，大马戏团里什么狮子、老虎、大象、狗熊、"
    "甚至于笨驴，都能表演一些玩艺儿，可是谁见过耍猫呢？（昨天才听说：苏联的某"
    "马戏团里确有耍猫的，我当然还没亲眼见过。）",
)


def _question(repo, question_id: str):
    return repo.by_id(question_id).question


def test_cat_material_restores_paragraph_breaks(repo):
    material = repo.materials["m-g6v1u3-001"]
    assert material.title == "猫（节选）"
    paragraphs = material.body.splitlines()
    assert paragraphs == list(CAT_PARAGRAPHS), (
        f"材料 m-g6v1u3-001 应恢复为 {len(CAT_PARAGRAPHS)} 个自然段，"
        f"实测 {len(paragraphs)} 段：{paragraphs}"
    )


def test_cat_material_text_is_preserved_after_splitting(repo):
    material = repo.materials["m-g6v1u3-001"]
    assert "".join(material.body.splitlines()) == "".join(CAT_PARAGRAPHS)
    assert material.body.count("\n") == len(CAT_PARAGRAPHS) - 1


def test_cat_questions_refer_to_existing_paragraphs(repo):
    first = _question(repo, "g6v1u3-036")
    second = _question(repo, "g6v1u3-037")
    paragraphs = repo.materials["m-g6v1u3-001"].body.splitlines()

    assert first.stem == "第一自然段写了猫的哪些性格特点？请各举一个例子说明。"
    assert second.stem == "用简洁的语言概括第二自然段的主要内容。"
    for keyword in ("老实", "贪玩", "尽职"):
        assert keyword in paragraphs[0], f"第一自然段缺少「{keyword}」"
    assert "高兴" in paragraphs[1] and "不高兴" in paragraphs[1], (
        "第二自然段应包含猫高兴与不高兴两面"
    )
    assert "老实" in first.answer and "尽职" in first.answer
    assert "高兴" in second.answer and "不高兴" in second.answer


def test_essay_explanation_drops_stale_grid_layout_note(repo):
    question = _question(repo, "g6v1u2-037")
    assert "作文格排版尚未实现" not in question.explanation
    assert "本题为习作题，没有唯一答案。" in question.explanation
    for keyword in ("内容", "结构", "语言", "书写"):
        assert keyword in question.explanation


def test_no_question_keeps_stale_grid_layout_note(repo):
    offenders = [
        question.id
        for question in repo.questions()
        if "作文格排版尚未实现" in question.explanation
    ]
    assert offenders == []
