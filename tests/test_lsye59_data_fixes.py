"""LSYE-59 待审题库质检后的数据修正回归测试。

钉住第 5/6/7 单元题目（原 draft 质检范围）在质检报告「必须修正 / 建议核对」中确认要改的口径：
- 解析汉字结构 / 课文引文 / 词表出处；
- T10 缺 answer_blanks、T11 称呼问候、T6 选词与括号、T2 词语出处；
- 「掉尾」释义与教材注释、同单元 023 解析保持一致。

这些断言在数据修正前应当失败（红），修正后转绿。数据内容断言不绑定审核状态
（页面审校流程可把题目从 draft 推进到 approved；LSYE-60 已统一 approve 第 5–8 单元）。
"""

from __future__ import annotations


def _question(repo, question_id: str):
    return repo.by_id(question_id).question


def test_unit5_003_explanation_fixes_zhe_component(repo):
    question = _question(repo, "g6v1u5-003")
    assert "禾木旁加「甘」" not in question.explanation
    assert "草字头" in question.explanation
    assert "庶" in question.explanation


def test_unit5_033_has_answer_blanks_and_complete_station_passage(repo):
    question = _question(repo, "g6v1u5-033")
    assert question.answer_blanks == ["靠", "蜜", "意"]
    assert question.answer == "靠；蜜；意"
    assert "喷水池中间堆起一座小小的假山" in question.stem
    assert "假山上栽着一棵尺把高的小树" in question.stem
    assert question.stem.count("停考") == 1
    assert question.stem.count("密蜂") == 1
    assert question.stem.count("春义") == 1


def test_unit5_034_answer_includes_greeting_matching_rubric(repo):
    question = _question(repo, "g6v1u5-034")
    assert question.answer.startswith("同学们，大家好！")
    assert "有称呼和问候" in question.explanation


def test_unit6_006_explanation_fixes_nue_structure(repo):
    question = _question(repo, "g6v1u6-006")
    assert "下面是「虍」的变形" not in question.explanation
    assert "上面是虎字头「虍」" in question.explanation


def test_unit6_007_explanation_fixes_he_structure(repo):
    question = _question(repo, "g6v1u6-007")
    assert "上面是两个「土」" not in question.explanation
    assert "「壑」上面是「㕡」，下面是「土」" in question.explanation


def test_unit6_008_uses_words_from_sanhei_and_land(repo):
    question = _question(repo, "g6v1u6-008")
    assert question.answer_blanks == ["旱天", "软床", "荞麦", "公粮", "闺女", "毛驴"]
    assert question.pinyin_hints == [
        "hàn tiān",
        "ruǎn chuáng",
        "qiáo mài",
        "gōng liáng",
        "guī nǚ",
        "máo lǘ",
    ]
    assert question.answer == "；".join(question.answer_blanks)
    assert "土匪" not in question.answer
    assert "枕头" not in question.answer
    assert "土块" not in question.answer


def test_unit6_016_quote_matches_sanhei_and_land_text(repo):
    question = _question(repo, "g6v1u6-016")
    assert "钻进水底" not in question.stem
    assert "一见了水就连头带尾巴钻进水里" in question.stem


def test_unit6_020_explanation_identifies_ying_jing_miswriting(repo):
    question = _question(repo, "g6v1u6-020")
    assert "把「晶莹」写成了「荧晶」" in question.explanation
    assert "品字形结构" in question.explanation
    assert "两个字都写错了" in question.explanation


def test_unit6_022_explanation_fixes_han_component_direction(repo):
    question = _question(repo, "g6v1u6-022")
    assert "日字底" not in question.explanation
    assert "上面是「日」，下面是「干」" in question.explanation


def test_unit6_032_reported_speech_uses_na_and_restores_text(repo):
    question = _question(repo, "g6v1u6-032")
    assert "这树根下的淤泥也有两米厚" in question.stem
    assert question.answer == "老人说，那树根下的淤泥也有两米厚，都是好土。"
    assert "近指「这」改为远指「那」" in question.explanation


def test_unit7_013_t6_provides_word_choice_and_standard_bracket(repo):
    question = _question(repo, "g6v1u7-013")
    assert question.stem.startswith("选词填空：余音绕梁　黄钟大吕。")
    assert "（　　）" in question.stem
    assert "「　　　　」" not in question.stem
    assert question.answer == "余音绕梁"
    assert "黄钟大吕" in question.explanation


def test_unit7_023_uses_jinnang_word_present_in_text(repo):
    question = _question(repo, "g6v1u7-023")
    assert question.answer_blanks == ["书画", "玉轴", "牧童", "两股", "掉尾", "锦囊"]
    assert question.pinyin_hints[-1] == "jǐn náng"
    assert question.answer == "；".join(question.answer_blanks)
    assert "婢女" not in question.answer
    assert "锦囊" in question.explanation


def test_unit7_026_explanation_fixes_lin_structure(repo):
    question = _question(repo, "g6v1u7-026")
    assert "米字旁加「粦」" not in question.explanation
    assert "左边是「粦」，右边是「巛」" in question.explanation


def test_unit7_052_diaowei_matches_textbook_and_023_explanation(repo):
    question = _question(repo, "g6v1u7-052")
    other = _question(repo, "g6v1u7-023")
    assert "翘着尾巴" not in question.answer
    assert "摇着尾巴" in question.answer
    assert "翘起尾巴" not in question.explanation
    assert "摇着尾巴" in question.explanation
    assert "摇动、摆动" in other.explanation


def test_unit7_approved_008_options_and_explanation_use_yaozhe(repo):
    question = _question(repo, "g6v1u7-008")
    assert question.review_status.value == "approved"
    assert all("翘着尾巴" not in option for option in question.options)
    assert "画上的牛摇着尾巴相斗" in question.options[3]
    assert question.answer == "D"
    assert "翘着尾巴" not in question.explanation
    assert "画上的牛却摇着尾巴相斗" in question.explanation


def test_unit7_approved_021_answers_use_yaozhe(repo):
    question = _question(repo, "g6v1u7-021")
    assert question.review_status.value == "approved"
    assert "翘着尾巴" not in question.answer
    assert "画上的牛却摇着尾巴相斗" in question.answer_blanks[0]
    assert "画上的牛却摇着尾巴相斗" in question.answer
    assert question.answer == "；".join(question.answer_blanks)


def test_unit7_all_questions_use_shaking_not_raised_tail_for_diaowei(repo):
    offenders = []
    for question in repo.questions():
        if (question.grade, question.volume, question.unit) != (6, 1, 7):
            continue
        texts = [
            question.stem,
            question.answer,
            question.explanation,
            *question.options,
            *question.answer_blanks,
        ]
        if any("翘着尾巴" in text or "翘起尾巴" in text for text in texts):
            offenders.append(question.id)
    assert offenders == []
