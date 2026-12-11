"""整库校验：`teacher-tiku validate` 的实现（ADR 0002 §9）。

两段式：先收加载期错误（YAML 解析、路径、id 重复），再逐题跑 `checks.check_question`
并补上跨题规则（重复、材料未引用、映射悬空）。
"""

from __future__ import annotations

from teacher_tiku.data.checks import CheckContext, check_question
from teacher_tiku.data.repository import LoadedQuestion, Repository
from teacher_tiku.models.enums import Severity
from teacher_tiku.report import Report

# 卷式规格 §4 的 V1 题型集合：缺一个都算白名单被改坏了。
REQUIRED_V1_TYPES = [f"T{i}" for i in range(1, 17)]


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
    report.extend(_check_lesson_mapping(repo))

    for item in repo.loaded:
        report.extend(_validate_one(repo, item))

    return report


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
