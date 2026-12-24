"""六下古诗文/名言默写固定文本（LSYE-65）。

验收口径：
- `dictation-texts.yaml` 末尾追加 grade=6, volume=2 的固定文本，覆盖统编版六年级下册
  教材内要求背诵的古诗文、文言文、古诗词诵读 10 首、日积月累名言及背诵篇目；
- id 格式 `d-6-2-<unit>-<NN>`，unit 按「教材第 1–6 单元 + 古诗词诵读 unit 7」约定；
- 每条的 title/unit/source_note/body 非空，body 含全角标点、用字从统编版教材；
- 六上既有条目不被删改；整库 validate 无 error / warning。
"""

from __future__ import annotations

import re
import unicodedata

from teacher_tiku.data.repository import load_repository
from teacher_tiku.data.validator import validate_repository
from tests.test_helpers import REPO_ROOT

# 统编版六年级下册教材要求背诵的篇目（已按教材目录核对）：
# 第一单元《古诗三首》+ 语文园地一「日积月累」；第二单元语文园地二「日积月累」；
# 第三单元《匆匆》；第四单元《古诗三首》+《为人民服务》+ 语文园地四「日积月累」；
# 第五单元《文言文二则》+ 语文园地五「日积月累」；古诗词诵读（unit 7）10 首。
EXPECTED_G6V2_TEXTS: dict[str, dict[str, object]] = {
    # ---------------- 第一单元 ----------------
    "d-6-2-1-01": {
        "title": "寒食",
        "unit": 1,
        "key_lines": [
            "春城无处不飞花，寒食东风御柳斜。",
            "日暮汉宫传蜡烛，轻烟散入五侯家。",
        ],
    },
    "d-6-2-1-02": {
        "title": "迢迢牵牛星",
        "unit": 1,
        "key_lines": [
            "迢迢牵牛星，皎皎河汉女。",
            "纤纤擢素手，札札弄机杼。",
            "终日不成章，泣涕零如雨。",
            "河汉清且浅，相去复几许。",
            "盈盈一水间，脉脉不得语。",
        ],
    },
    "d-6-2-1-03": {
        "title": "十五夜望月",
        "unit": 1,
        "key_lines": [
            "中庭地白树栖鸦，冷露无声湿桂花。",
            "今夜月明人尽望，不知秋思落谁家。",
        ],
    },
    "d-6-2-1-04": {
        "title": "长歌行",
        "unit": 1,
        "key_lines": [
            "青青园中葵，朝露待日晞。",
            "阳春布德泽，万物生光辉。",
            "常恐秋节至，焜黄华叶衰。",
            "百川东到海，何时复西归？",
            "少壮不努力，老大徒伤悲！",
        ],
    },
    # ---------------- 第二单元 ----------------
    "d-6-2-2-01": {
        "title": "语文园地二·日积月累",
        "unit": 2,
        "key_lines": [
            "读书须用意，一字值千金。",
            "莫道君行早，更有早行人。",
            "听君一席话，胜读十年书。",
            "路遥知马力，日久见人心。",
            "近水知鱼性，近山识鸟音。",
        ],
    },
    # ---------------- 第三单元 ----------------
    "d-6-2-3-01": {
        "title": "匆匆",
        "unit": 3,
        "key_lines": [
            "燕子去了，有再来的时候；杨柳枯了，有再青的时候；桃花谢了，有再开的时候。",
            "去的尽管去了，来的尽管来着，去来的中间，又怎样地匆匆呢？",
            "洗手的时候，日子从水盆里过去；吃饭的时候，日子从饭碗里过去；"
            "默默时，便从凝然的双眼前过去",
            "你聪明的，告诉我，我们的日子为什么一去不复返呢？",
        ],
    },
    # ---------------- 第四单元 ----------------
    "d-6-2-4-01": {
        "title": "马诗",
        "unit": 4,
        "key_lines": [
            "大漠沙如雪，燕山月似钩。",
            "何当金络脑，快走踏清秋。",
        ],
    },
    "d-6-2-4-02": {
        "title": "石灰吟",
        "unit": 4,
        "key_lines": [
            "千锤万凿出深山，烈火焚烧若等闲。",
            "粉骨碎身浑不怕，要留清白在人间。",
        ],
    },
    "d-6-2-4-03": {
        "title": "竹石",
        "unit": 4,
        "key_lines": [
            "咬定青山不放松，立根原在破岩中。",
            "千磨万击还坚劲，任尔东西南北风。",
        ],
    },
    "d-6-2-4-04": {
        "title": "为人民服务",
        "unit": 4,
        "key_lines": [
            "我们的共产党和共产党所领导的八路军、新四军，是革命的队伍。",
            "人固有一死，或重于泰山，或轻于鸿毛。",
            "为人民利益而死，就比泰山还重；",
            "只要我们为人民的利益坚持好的，为人民的利益改正错的，我们这个队伍就一定会兴旺起来。",
            "使整个人民团结起来。",
        ],
    },
    "d-6-2-4-05": {
        "title": "语文园地四·日积月累",
        "unit": 4,
        "key_lines": [
            "有意栽花花不发，无心插柳柳成荫。",
            "良药苦口利于病，忠言逆耳利于行。",
            "树欲静而风不止，子欲养而亲不待。",
            "常将有日思无日，莫把无时当有时。",
            "书到用时方恨少，事非经过不知难。",
        ],
    },
    # ---------------- 第五单元 ----------------
    "d-6-2-5-01": {
        "title": "学弈",
        "unit": 5,
        "key_lines": [
            "弈秋，通国之善弈者也。",
            "使弈秋诲二人弈，其一人专心致志，惟弈秋之为听；",
            "一人虽听之，一心以为有鸿鹄将至，思援弓缴而射之。",
            "为是其智弗若与？曰：非然也。",
        ],
    },
    "d-6-2-5-02": {
        "title": "两小儿辩日",
        "unit": 5,
        "key_lines": [
            "孔子东游，见两小儿辩斗，问其故。",
            "我以日始出时去人近，而日中时远也。",
            "日初出大如车盖，及日中则如盘盂，此不为远者小而近者大乎？",
            "日初出沧沧凉凉，及其日中如探汤，此不为近者热而远者凉乎？",
            "孔子不能决也。",
            "两小儿笑曰：“孰为汝多知乎？”",
        ],
    },
    "d-6-2-5-03": {
        "title": "语文园地五·日积月累",
        "unit": 5,
        "key_lines": [
            "穷则变，变则通，通则久。——《周易》",
            "苟日新，日日新，又日新。——《礼记》",
            "青，取之于蓝而青于蓝。——《荀子》",
            "苟利于民，不必法古；苟周于事，不必循旧。——《淮南子》",
        ],
    },
    # ---------------- 古诗词诵读（unit 7） ----------------
    "d-6-2-7-01": {
        "title": "采薇（节选）",
        "unit": 7,
        "key_lines": [
            "昔我往矣，杨柳依依。",
            "今我来思，雨雪霏霏。",
            "行道迟迟，载渴载饥。",
            "我心伤悲，莫知我哀！",
        ],
    },
    "d-6-2-7-02": {
        "title": "送元二使安西",
        "unit": 7,
        "key_lines": [
            "渭城朝雨浥轻尘，客舍青青柳色新。",
            "劝君更尽一杯酒，西出阳关无故人。",
        ],
    },
    "d-6-2-7-03": {
        "title": "春夜喜雨",
        "unit": 7,
        "key_lines": [
            "好雨知时节，当春乃发生。",
            "随风潜入夜，润物细无声。",
            "野径云俱黑，江船火独明。",
            "晓看红湿处，花重锦官城。",
        ],
    },
    "d-6-2-7-04": {
        "title": "早春呈水部张十八员外",
        "unit": 7,
        "key_lines": [
            "天街小雨润如酥，草色遥看近却无。",
            "最是一年春好处，绝胜烟柳满皇都。",
        ],
    },
    "d-6-2-7-05": {
        "title": "江上渔者",
        "unit": 7,
        "key_lines": [
            "江上往来人，但爱鲈鱼美。",
            "君看一叶舟，出没风波里。",
        ],
    },
    "d-6-2-7-06": {
        "title": "泊船瓜洲",
        "unit": 7,
        "key_lines": [
            "京口瓜洲一水间，钟山只隔数重山。",
            "春风又绿江南岸，明月何时照我还？",
        ],
    },
    "d-6-2-7-07": {
        "title": "游园不值",
        "unit": 7,
        "key_lines": [
            "应怜屐齿印苍苔，小扣柴扉久不开。",
            "春色满园关不住，一枝红杏出墙来。",
        ],
    },
    "d-6-2-7-08": {
        "title": "卜算子·送鲍浩然之浙东",
        "unit": 7,
        "key_lines": [
            "水是眼波横，山是眉峰聚。",
            "欲问行人去那边？眉眼盈盈处。",
            "才始送春归，又送君归去。",
            "若到江南赶上春，千万和春住。",
        ],
    },
    "d-6-2-7-09": {
        "title": "浣溪沙",
        "unit": 7,
        "key_lines": [
            "游蕲水清泉寺，寺临兰溪，溪水西流。",
            "山下兰芽短浸溪，松间沙路净无泥。",
            "萧萧暮雨子规啼。",
            "谁道人生无再少？门前流水尚能西！",
            "休将白发唱黄鸡。",
        ],
    },
    "d-6-2-7-10": {
        "title": "清平乐",
        "unit": 7,
        "key_lines": [
            "春归何处？寂寞无行路。",
            "若有人知春去处，唤取归来同住。",
            "春无踪迹谁知？除非问取黄鹂。",
            "百啭无人能解，因风飞过蔷薇。",
        ],
    },
}

# 六上既有条目快照：LSYE-65 只允许在文件末尾追加，不允许删改这 10 条。
EXPECTED_G6V1_TEXTS: dict[str, tuple[str, str]] = {
    "d-6-1-7-01": (
        "伯牙鼓琴",
        "伯牙鼓琴，锺子期听之。方鼓琴而志在太山，锺子期曰：“善哉乎鼓琴，巍巍乎若太山。”"
        "少选之间而志在流水，锺子期又曰：“善哉乎鼓琴，汤汤乎若流水。”"
        "锺子期死，伯牙破琴绝弦，终身不复鼓琴，以为世无足复为鼓琴者。",
    ),
    "d-6-1-7-02": (
        "书戴嵩画牛",
        "蜀中有杜处士，好书画，所宝以百数。有戴嵩《牛》一轴，尤所爱，锦囊玉轴，常以自随。"
        "一日曝书画，有一牧童见之，拊掌大笑，曰：“此画斗牛也。牛斗，力在角，尾搐入两股间，"
        "今乃掉尾而斗，谬矣。”处士笑而然之。古语有云：“耕当问奴，织当问婢。”不可改也。",
    ),
    "d-6-1-1-01": ("宿建德江", "移舟泊烟渚，日暮客愁新。野旷天低树，江清月近人。"),
    "d-6-1-1-02": (
        "六月二十七日望湖楼醉书",
        "黑云翻墨未遮山，白雨跳珠乱入船。卷地风来忽吹散，望湖楼下水如天。",
    ),
    "d-6-1-1-03": (
        "西江月·夜行黄沙道中",
        "明月别枝惊鹊，清风半夜鸣蝉。稻花香里说丰年，听取蛙声一片。"
        "七八个星天外，两三点雨山前。旧时茅店社林边，路转溪桥忽见。",
    ),
    "d-6-1-1-04": (
        "过故人庄",
        "故人具鸡黍，邀我至田家。绿树村边合，青山郭外斜。"
        "开轩面场圃，把酒话桑麻。待到重阳日，还来就菊花。",
    ),
    "d-6-1-2-01": (
        "七律·长征",
        "红军不怕远征难，万水千山只等闲。五岭逶迤腾细浪，乌蒙磅礴走泥丸。"
        "金沙水拍云崖暖，大渡桥横铁索寒。更喜岷山千里雪，三军过后尽开颜。",
    ),
    "d-6-1-6-01": (
        "浪淘沙（其一）",
        "九曲黄河万里沙，浪淘风簸自天涯。如今直上银河去，同到牵牛织女家。",
    ),
    "d-6-1-6-02": (
        "江南春",
        "千里莺啼绿映红，水村山郭酒旗风。南朝四百八十寺，多少楼台烟雨中。",
    ),
    "d-6-1-6-03": (
        "书湖阴先生壁",
        "茅檐长扫净无苔，花木成畦手自栽。一水护田将绿绕，两山排闼送青来。",
    ),
}

_ID_PATTERN = re.compile(r"^d-6-2-([1-7])-(\d{2})$")


def _g6v2_texts(repo):
    return [
        text for text in repo.dictation.texts if text.grade == 6 and text.volume == 2
    ]


def test_g6v2_dictation_texts_cover_the_textbook_recitation_list(repo):
    """红：六下条目缺失时，本测试因 id 清单对不上而失败。"""
    texts = {text.id: text for text in _g6v2_texts(repo)}
    assert set(texts) == set(EXPECTED_G6V2_TEXTS), (
        f"六下固定文本 id 清单与教材核对清单不一致："
        f"缺失 {sorted(set(EXPECTED_G6V2_TEXTS) - set(texts))}，"
        f"多出 {sorted(set(texts) - set(EXPECTED_G6V2_TEXTS))}"
    )

    for text_id, expected in EXPECTED_G6V2_TEXTS.items():
        text = texts[text_id]
        assert text.title == expected["title"], (
            f"{text_id} 的 title 应为 {expected['title']!r}"
        )
        assert text.unit == expected["unit"], (
            f"{text_id} 的 unit 应为 {expected['unit']}"
        )
        for key_line in expected["key_lines"]:
            assert key_line in text.body, (
                f"{text_id}《{text.title}》正文缺少教材原句：{key_line!r}"
            )


def test_g6v2_dictation_texts_have_required_fields_and_fullwidth_textbook_punctuation(
    repo,
):
    texts = _g6v2_texts(repo)
    assert texts, "data/knowledge/dictation-texts.yaml 里没有任何六年级下册固定文本"

    for text in texts:
        match = _ID_PATTERN.match(text.id)
        assert match, f"{text.id} 不符合 d-6-2-<unit>-<NN> 的 id 格式"
        assert int(match.group(1)) == text.unit, (
            f"{text.id} 的 unit 与 id 中的单元号不一致"
        )
        assert text.title.strip(), f"{text.id} 的 title 为空"
        assert text.source_note and text.source_note.strip(), (
            f"{text.id} 缺少 source_note"
        )
        assert "统编版六年级下册" in text.source_note, (
            f"{text.id} 的 source_note 要写明据统编版六年级下册哪一单元/哪一课"
        )
        assert "用字" in text.source_note and "标点" in text.source_note, (
            f"{text.id} 的 source_note 要写明用字与标点依据"
        )
        assert text.body.strip(), f"{text.id} 的 body 为空"
        assert unicodedata.is_normalized("NFC", text.body), (
            f"{text.id} 的 body 未做 NFC 归一化"
        )
        assert any(char in "，。；：？！、“”《》" for char in text.body), (
            f"{text.id} 的 body 缺少全角标点：{text.body!r}"
        )
        assert not any(char != "\n" and char.isascii() for char in text.body), (
            f"{text.id} 的 body 含半角字符：{text.body!r}"
        )


def test_g6v2_dictation_text_ids_do_not_collide_with_existing_texts(repo):
    all_ids = [text.id for text in repo.dictation.texts]
    assert len(all_ids) == len(set(all_ids)), "固定文本库出现重复 id"
    assert not set(EXPECTED_G6V2_TEXTS) & set(EXPECTED_G6V1_TEXTS), (
        "六下 id 不得与六上条目冲突"
    )
    known_g6v1_ids = {
        text.id for text in repo.dictation.texts if text.grade == 6 and text.volume == 1
    }
    assert set(EXPECTED_G6V2_TEXTS).isdisjoint(known_g6v1_ids), (
        "六下 id 不得与已有六上条目冲突"
    )


def test_g6v2_answers_match_within_their_own_grade_volume_and_unit(repo):
    cases = [
        ("春城无处不飞花", 1),
        ("相去复几许", 1),
        ("少壮不努力，老大徒伤悲！", 1),
        ("听君一席话，胜读十年书。", 2),
        ("去的尽管去了，来的尽管来着，去来的中间，又怎样地匆匆呢？", 3),
        ("何当金络脑，快走踏清秋。", 4),
        ("人固有一死，或重于泰山，或轻于鸿毛。", 4),
        ("有意栽花花不发，无心插柳柳成荫。", 4),
        ("惟弈秋之为听", 5),
        ("孰为汝多知乎", 5),
        ("苟利于民，不必法古；苟周于事，不必循旧。", 5),
        ("今我来思，雨雪霏霏。", 7),
        ("若有人知春去处，唤取归来同住。", 7),
    ]
    for answer, unit in cases:
        hit, elsewhere = repo.dictation.match(answer, grade=6, volume=2, unit=unit)
        assert hit is not None, f"答案 {answer!r} 未命中六下 unit {unit} 的固定文本"
        assert elsewhere is None, f"答案 {answer!r} 不应先在别处命中"


def test_g6v1_dictation_texts_are_untouched(repo):
    g6v1 = [
        text for text in repo.dictation.texts if text.grade == 6 and text.volume == 1
    ]
    assert [text.id for text in g6v1] == list(EXPECTED_G6V1_TEXTS), (
        "六上既有固定文本条数或 id 被改动（本单只允许在末尾追加六下条目）"
    )
    for text in g6v1:
        title, body = EXPECTED_G6V1_TEXTS[text.id]
        assert text.title == title, f"六上条目 {text.id} 的 title 被改动"
        assert text.body == body, f"六上条目 {text.id} 的 body 被改动"


def test_g6v2_data_adds_no_validation_errors_or_warnings():
    report = validate_repository(load_repository(REPO_ROOT / "data"))
    assert [issue.message for issue in report.errors] == []
    assert [issue.message for issue in report.warnings] == []
