"""整库校验：`teacher-tiku validate` 的实现（ADR 0002 §9）。

两段式：先收加载期错误（YAML 解析、路径、id 重复），再逐题跑 `checks.check_question`
并补上跨题规则（重复、材料未引用、映射悬空）。
"""

from __future__ import annotations

import re
import unicodedata

from teacher_tiku.data.checks import CheckContext, check_question
from teacher_tiku.data.repository import LoadedQuestion, Repository
from teacher_tiku.models.enums import QuestionSource, Severity
from teacher_tiku.models.knowledge import nfc
from teacher_tiku.report import Report

# 卷式规格 §4 的 V1 题型集合：缺一个都算白名单被改坏了。
REQUIRED_V1_TYPES = [f"T{i}" for i in range(1, 17)]

# 需求基线 §2：V1 = 六年级上/下册 × 期中/期末。四档配比缺一个都组不出卷。
REQUIRED_V1_PROFILES = [
    (6, volume, exam) for volume in (1, 2) for exam in ("midterm", "final")
]


def context_for(repo: Repository, question) -> CheckContext:
    from teacher_tiku.models.question import Question  # 局部导入避免循环

    assert isinstance(question, Question)
    return CheckContext(
        curriculum=repo.curriculum_of(question.grade, question.volume),
        knowledge=repo.knowledge,
        lesson_mapping=repo.lesson_mapping,
        question_types=repo.question_types,
        dictation=repo.dictation,
        pinyin_whitelist=repo.pinyin_whitelist,
    )


def validate_repository(repo: Repository) -> Report:
    report = Report()
    report.extend(repo.load_errors)

    report.extend(_check_question_type_table(repo))
    report.extend(_check_paper_profiles(repo))
    report.extend(_check_lesson_mapping(repo))
    report.extend(_check_stem_duplicates(repo))
    report.extend(_check_reading_prefix(repo))

    for item in repo.loaded:
        report.extend(_validate_one(repo, item))

    return report


def normalize_stem(text: str) -> str:
    """题干比对口径：NFC 后去掉所有标点与空白，再 casefold。

    只差标点或空格的题干对老师是同一道题，算重复（LSYE-17 的去重口径）。
    不做同义词/繁简归并：那是模型判断，不是确定性规则。
    """
    kept = [
        char
        for char in nfc(text)
        if not char.isspace() and unicodedata.category(char)[0] not in {"P", "Z"}
    ]
    return "".join(kept).casefold()


def _check_stem_duplicates(repo: Repository) -> list:
    """生成题的题干不得与同（册 / 单元 / 课文 / 题型）下的任何题重复。

    为什么只约束 `source: generated`：既有题是人工审过的，本任务的硬约束是
    「不改既有题的任何字段」，所以历史重复（例如 014/015 的同一句提示不同填空）
    不追溯；但生成流程不许再产出一道与它们撞车的新题。每题只跟「id 更小的题 +
    全部非生成题」比，一道重复只报一次。
    """
    from teacher_tiku.report import Issue

    groups: dict[tuple[int, int, int, str, str], list[LoadedQuestion]] = {}
    for item in repo.loaded:
        question = item.question
        key = (question.grade, question.volume, question.unit, question.lesson, question.type_code)
        groups.setdefault(key, []).append(item)

    issues: list[Issue] = []
    for (_, _, _, lesson, type_code), items in groups.items():
        for item in items:
            question = item.question
            if question.source is not QuestionSource.GENERATED:
                continue
            stem_key = normalize_stem(question.stem)
            if not stem_key:
                continue
            rivals = [
                other
                for other in items
                if other is not item
                and (other.question.source is not QuestionSource.GENERATED
                     or other.question.id < question.id)
                and normalize_stem(other.question.stem) == stem_key
            ]
            if not rivals:
                continue
            issues.append(
                Issue(
                    Severity.ERROR,
                    f"{item.rel}#{question.id}",
                    f"题干与 {'、'.join(other.question.id for other in rivals)} 重复"
                    f"（{lesson}·{type_code} 下同题干算重复，只差标点或空格也算）",
                    "stem.duplicate",
                )
            )
    return issues


_READING_PREFIX_RE = re.compile(r"^\s*阅读《")
_REPEATED_MATERIAL_HINT_RE = re.compile(r"完成练习|阅读短文")


def _check_reading_prefix(repo: Repository) -> list:
    """带 `material_id` 的生成题不得在题干里重复材料提示（LSYE-46）。

    材料标题和正文已经在卷面上单独印过一次，小题题干再写「阅读《…》节选，」
    或「节选，完成练习」只是重复噪音，学生要读两遍同一个定位信息。

    只约束 `source: generated`：第七单元 g6v1u7-020 / 021 是人工审定的
    `source: own` 旧题（保留「（1）（2）」表单式题干），LSYE-46 的硬约束是
    「不动第七单元数据、其他题目」，所以按 `stem.duplicate` 的前例不追溯既有题；
    这条规则用来防止生成流程再把这些前缀加回来。
    """
    from teacher_tiku.report import Issue

    issues: list[Issue] = []
    for item in repo.loaded:
        question = item.question
        if question.source is not QuestionSource.GENERATED or not question.material_id:
            continue
        stem = question.stem
        if not (
            _READING_PREFIX_RE.search(stem) or _REPEATED_MATERIAL_HINT_RE.search(stem)
        ):
            continue
        issues.append(
            Issue(
                Severity.ERROR,
                f"{item.rel}#{question.id}",
                "题干已挂 material_id，不得以「阅读《」开头或含「节选，完成练习」"
                "这类重复材料提示（材料已在卷面单独出现）",
                "stem.reading_prefix",
            )
        )
    return issues


def _validate_one(repo: Repository, item: LoadedQuestion) -> list:
    from teacher_tiku.report import Issue

    question = item.question
    location = f"{item.rel}#{question.id}"
    issues: list[Issue] = []
    issues.extend(check_question(question, context_for(repo, question), location))

    if question.material_id and question.material_id not in repo.materials:
        # 正常由加载期报出；这里兜一层，保证单题重跑时也不会漏。
        issues.append(
            Issue(
                Severity.ERROR,
                location,
                f"material_id {question.material_id!r} 不存在",
                "material.dangling",
            )
        )
    return issues


def _check_question_type_table(repo: Repository) -> list:
    from teacher_tiku.report import Issue

    issues: list[Issue] = []
    location = "data/config/question-types.yaml"
    available = {spec.code for spec in repo.question_types.types}
    for code in REQUIRED_V1_TYPES:
        if code not in available:
            issues.append(
                Issue(
                    Severity.ERROR,
                    location,
                    f"题型白名单缺 {code}（卷式规格 §4 的 V1 题型）",
                    "type.table",
                )
            )
    for spec in repo.question_types.types:
        if spec.score_min > spec.score_max:
            issues.append(
                Issue(
                    Severity.ERROR,
                    location,
                    f"{spec.code} 的 score_min({spec.score_min}) 大于 score_max({spec.score_max})",
                    "type.table",
                )
            )
    return issues


def _check_paper_profiles(repo: Repository) -> list:
    """四档配比齐全（需求基线 §2 的 V1 范围）；配比自洽性在加载期已报。"""
    from teacher_tiku.report import Issue

    issues: list[Issue] = []
    location = "data/config/paper-profiles.yaml"
    for grade, volume, exam in REQUIRED_V1_PROFILES:
        if repo.paper_profiles.find(grade, volume, exam) is None:
            season = "上册" if volume == 1 else "下册"
            label = "期中" if exam == "midterm" else "期末"
            issues.append(
                Issue(
                    Severity.ERROR,
                    location,
                    f"缺 {grade} 年级{season}的{label}卷配比（V1 四档：六上/六下 × 期中/期末）",
                    "paper-profile.missing",
                )
            )
    return issues


def _check_lesson_mapping(repo: Repository) -> list:
    from teacher_tiku.report import Issue

    issues: list[Issue] = []
    location = "data/knowledge/lesson-mapping.yaml"
    defined = repo.knowledge.ids()
    for entry in repo.lesson_mapping.mappings:
        for point_id in entry.knowledge_points:
            if point_id not in defined:
                issues.append(
                    Issue(
                        Severity.ERROR,
                        location,
                        f"{entry.lesson} 映射到未定义的知识点 {point_id!r}",
                        "knowledge.undefined",
                    )
                )
        curriculum = repo.curriculum_of(entry.grade, entry.volume)
        if curriculum is None:
            issues.append(
                Issue(
                    Severity.WARNING,
                    location,
                    f"映射里的 {entry.grade} 年级{'上' if entry.volume == 1 else '下'}册没有教材目录",
                    "scope.curriculum-missing",
                )
            )
        elif not curriculum.has_lesson(entry.unit, entry.lesson):
            issues.append(
                Issue(
                    Severity.ERROR,
                    location,
                    f"映射里的课文 {entry.lesson!r} 不在第 {entry.unit} 单元目录里",
                    "scope.lesson",
                )
            )
    return issues
