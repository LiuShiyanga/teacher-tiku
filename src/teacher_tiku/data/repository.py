"""题库仓库：一次加载、内存复合索引、按范围查询（ADR 0002 §7）。

索引键固定为 `(grade, volume, unit, type_code, review_status)`——这是 `selection`
需要的组合查询，也是将来建 SQLite 索引时的列序。SQLite 只是可重建索引，不是事实来源。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml
from pydantic import ValidationError

from teacher_tiku.data.loader import load_yaml, resolve_data_root
from teacher_tiku.models.bank import QuestionBankFile
from teacher_tiku.models.curriculum import Curriculum
from teacher_tiku.models.enums import ReviewStatus, Severity
from teacher_tiku.models.knowledge import (
    DictationTexts,
    KnowledgePoints,
    LessonMapping,
    PinyinWhitelist,
)
from teacher_tiku.models.paper_profile import PaperProfileTable
from teacher_tiku.models.question import Material, Question
from teacher_tiku.models.question_types import QuestionTypeTable
from teacher_tiku.report import Issue

IndexKey = tuple[int, int, int, str, str]
_PATH_RE = re.compile(r"^grade-(?P<grade>[1-6])-vol-(?P<volume>[12])/unit-(?P<unit>\d{1,2})\.yaml$")


@dataclass(frozen=True)
class LoadedQuestion:
    question: Question
    path: Path  # 文件绝对路径
    rel: str  # 相对 data 根父目录的路径，报错用


@dataclass
class Repository:
    data_root: Path
    curriculum: dict[tuple[int, int], Curriculum] = field(default_factory=dict)
    knowledge: KnowledgePoints = field(default_factory=KnowledgePoints)
    lesson_mapping: LessonMapping = field(default_factory=LessonMapping)
    question_types: QuestionTypeTable = field(default_factory=QuestionTypeTable)
    paper_profiles: PaperProfileTable = field(default_factory=PaperProfileTable)
    dictation: DictationTexts = field(default_factory=DictationTexts)
    pinyin_whitelist: PinyinWhitelist = field(default_factory=PinyinWhitelist)
    bank_files: list[tuple[Path, QuestionBankFile]] = field(default_factory=list)
    loaded: list[LoadedQuestion] = field(default_factory=list)
    materials: dict[str, Material] = field(default_factory=dict)
    load_errors: list[Issue] = field(default_factory=list)
    index: dict[IndexKey, list[LoadedQuestion]] = field(default_factory=dict)

    # ---- 基本视图 -------------------------------------------------------

    def by_id(self, question_id: str) -> LoadedQuestion | None:
        for item in self.loaded:
            if item.question.id == question_id:
                return item
        return None

    def questions(self) -> list[Question]:
        return [item.question for item in self.loaded]

    def curriculum_of(self, grade: int, volume: int) -> Curriculum | None:
        return self.curriculum.get((grade, volume))

    def rel(self, path: Path) -> str:
        try:
            return path.resolve().relative_to(self.data_root.parent).as_posix()
        except ValueError:
            return path.resolve().as_posix()

    # ---- 复合索引查询 -----------------------------------------------

    def query(
        self,
        *,
        grade: int,
        volume: int,
        unit: int | None = None,
        type_codes: set[str] | None = None,
        review_status: ReviewStatus | None = None,
    ) -> list[LoadedQuestion]:
        hits: list[LoadedQuestion] = []
        for key, items in self.index.items():
            k_grade, k_volume, k_unit, k_type, k_status = key
            if k_grade != grade or k_volume != volume:
                continue
            if unit is not None and k_unit != unit:
                continue
            if type_codes is not None and k_type not in type_codes:
                continue
            if review_status is not None and k_status != review_status.value:
                continue
            hits.extend(items)
        hits.sort(key=lambda item: item.question.id)
        return hits

    def index_size(self) -> int:
        return sum(len(items) for items in self.index.values())


def load_repository(data_root: str | Path | None = None) -> Repository:
    root = resolve_data_root(data_root)
    repo = Repository(data_root=root)

    _load_question_types(root, repo)
    _load_paper_profiles(root, repo)
    _load_curriculum(root, repo)
    _load_knowledge(root, repo)
    _load_questions(root, repo)
    _build_index(repo)
    return repo


def _rel(root: Path, path: Path) -> str:
    try:
        return path.resolve().relative_to(root.parent).as_posix()
    except ValueError:
        return path.as_posix()


def format_validation_error(exc: ValidationError) -> str:
    """把 pydantic 的错误压成一行行能读的话，并尽量带出题目 id。

    默认的 `questions.13.answer Field required` 老师看不懂；能拿到 input 里的 id
    就写成「题目 g6v1u7-014：字段 answer 缺失」。
    """
    parts: list[str] = []
    message_zh = {
        "Field required": "缺失（必填）",
        "Extra inputs are not permitted": "不允许的字段",
        "Input should be a valid integer": "应为整数",
    }
    for error in exc.errors():
        loc = [str(item) for item in error.get("loc", ())]
        field = ".".join(loc)
        data = error.get("input")
        question_id = data.get("id") if isinstance(data, dict) else None
        message = message_zh.get(str(error.get("msg", "")), str(error.get("msg", "")))
        if question_id:
            parts.append(f"题目 {question_id}：字段 {loc[-1] if loc else field} {message}")
        else:
            parts.append(f"{field}：{message}")
    return "；".join(parts)


def _load_question_types(root: Path, repo: Repository) -> None:
    path = root / "config" / "question-types.yaml"
    if not path.is_file():
        repo.load_errors.append(
            Issue(
                Severity.ERROR,
                _rel(root, path),
                "缺少题型白名单文件 data/config/question-types.yaml",
                "schema",
            )
        )
        return
    try:
        repo.question_types = QuestionTypeTable.model_validate(load_yaml(path))
    except (ValidationError, ValueError) as exc:
        repo.load_errors.append(
            Issue(
                Severity.ERROR,
                _rel(root, path),
                f"题型表解析失败：{format_validation_error(exc)}",
                "schema",
            )
        )


def _load_paper_profiles(root: Path, repo: Repository) -> None:
    """卷式配比：组卷必读，缺文件/配比不自洽都算加载期错误（不静默用空配比）。"""
    path = root / "config" / "paper-profiles.yaml"
    if not path.is_file():
        repo.load_errors.append(
            Issue(
                Severity.ERROR,
                _rel(root, path),
                "缺少卷式配比文件 data/config/paper-profiles.yaml（组卷必读）",
                "schema",
            )
        )
        return
    try:
        repo.paper_profiles = PaperProfileTable.model_validate(load_yaml(path))
    except (ValidationError, ValueError) as exc:
        repo.load_errors.append(
            Issue(
                Severity.ERROR,
                _rel(root, path),
                f"卷式配比解析失败：{format_validation_error(exc)}",
                "schema",
            )
        )
        return
    for problem in repo.paper_profiles.problems(repo.question_types):
        repo.load_errors.append(
            Issue(Severity.ERROR, _rel(root, path), problem, "paper-profile.invalid")
        )


def _load_curriculum(root: Path, repo: Repository) -> None:
    for path in sorted((root / "curriculum").glob("*.yaml")):
        try:
            curriculum = Curriculum.model_validate(load_yaml(path))
        except (ValidationError, ValueError) as exc:
            repo.load_errors.append(
                Issue(
                    Severity.ERROR,
                    _rel(root, path),
                    f"教材目录解析失败：{format_validation_error(exc)}",
                    "schema",
                )
            )
            continue
        key = (curriculum.grade, curriculum.volume)
        if key in repo.curriculum:
            repo.load_errors.append(
                Issue(
                    Severity.ERROR,
                    _rel(root, path),
                    f"重复的 {curriculum.grade} 年级目录",
                    "schema.duplicate-file",
                )
            )
            continue
        repo.curriculum[key] = curriculum

        expected = f"grade-{curriculum.grade}-vol-{curriculum.volume}.yaml"
        if path.name != expected:
            repo.load_errors.append(
                Issue(
                    Severity.ERROR,
                    _rel(root, path),
                    f"文件名应为 {expected}（与文件内的 grade/volume 一致）",
                    "schema.path",
                )
            )


def _load_knowledge(root: Path, repo: Repository) -> None:
    knowledge_dir = root / "knowledge"
    specs = {
        "knowledge-points.yaml": ("knowledge", KnowledgePoints),
        "lesson-mapping.yaml": ("lesson_mapping", LessonMapping),
        "dictation-texts.yaml": ("dictation", DictationTexts),
        "pinyin-whitelist.yaml": ("pinyin_whitelist", PinyinWhitelist),
    }
    for filename, (attr, model) in specs.items():
        path = knowledge_dir / filename
        if not path.is_file():
            repo.load_errors.append(
                Issue(
                    Severity.ERROR,
                    _rel(root, path),
                    f"缺少知识点文件 data/knowledge/{filename}",
                    "schema",
                )
            )
            continue
        try:
            setattr(repo, attr, model.model_validate(load_yaml(path)))
        except (ValidationError, ValueError) as exc:
            repo.load_errors.append(
                Issue(
                    Severity.ERROR,
                    _rel(root, path),
                    f"解析失败：{format_validation_error(exc)}",
                    "schema",
                )
            )


def _validated_bank(payload: object, rel: str) -> tuple[QuestionBankFile | None, list[Issue]]:
    """校验一个单元文件。

    先整体校验；失败后**逐题恢复**——一道题写坏了不该让同文件另外 20 道题一起消失，
    否则 `review stats` / `select` 会被一个笔误卡住，也看不到其它错误。
    """
    issues: list[Issue] = []
    summary: Issue | None = None
    try:
        return QuestionBankFile.model_validate(payload), issues
    except ValidationError as exc:
        summary = Issue(
            Severity.ERROR, rel, f"题目文件有字段问题：{format_validation_error(exc)}", "schema"
        )

    if not isinstance(payload, dict):
        return None, ([summary] if summary else [])

    header = {
        key: payload.get(key, default)
        for key, default in (
            ("schema_version", 1),
            ("grade", 0),
            ("volume", 0),
            ("unit", 0),
        )
    }
    materials: list[Material] = []
    for index, raw in enumerate(payload.get("materials") or []):
        try:
            materials.append(Material.model_validate(raw))
        except ValidationError as exc:
            issues.append(
                Issue(
                    Severity.ERROR,
                    rel,
                    f"材料第 {index + 1} 条：{format_validation_error(exc)}",
                    "schema",
                )
            )
    questions: list[Question] = []
    for index, raw in enumerate(payload.get("questions") or []):
        try:
            questions.append(Question.model_validate(raw))
        except ValidationError as exc:
            question_id = raw.get("id") if isinstance(raw, dict) else None
            where = f"{rel}#{question_id}" if question_id else rel
            suffix = "" if question_id else f"（第 {index + 1} 道题）"
            issues.append(
                Issue(Severity.ERROR, where, f"{format_validation_error(exc)}{suffix}", "schema")
            )

    try:
        recovered = QuestionBankFile.model_validate(
            {**header, "materials": materials, "questions": questions}
        )
    except ValidationError:
        # 文件头本身坏了：整体报一次，连恢复都做不到
        return None, ([summary] if summary else []) + issues
    return recovered, issues


def _load_questions(root: Path, repo: Repository) -> None:
    questions_dir = root / "questions"
    paths = sorted(questions_dir.glob("**/*.yaml")) if questions_dir.is_dir() else []
    if not paths:
        repo.load_errors.append(
            Issue(Severity.ERROR, "data/questions", "题库目录下没有任何 YAML 文件", "schema")
        )

    seen_ids: dict[str, str] = {}
    for path in paths:
        rel = _rel(root, path)
        try:
            payload = load_yaml(path)
        except (yaml.YAMLError, OSError) as exc:
            repo.load_errors.append(
                Issue(Severity.ERROR, rel, f"YAML 语法错误，文件无法解析：{exc}", "schema")
            )
            continue

        bank, issues = _validated_bank(payload, rel)
        repo.load_errors.extend(issues)
        if bank is None:
            continue

        repo.bank_files.append((path, bank))

        # 文件头与路径一致性：防止「把题粘到错文件」
        try:
            relative = path.resolve().relative_to(questions_dir.resolve()).as_posix()
        except ValueError:
            relative = path.as_posix()
        match = _PATH_RE.match(relative)
        if match is None:
            repo.load_errors.append(
                Issue(
                    Severity.ERROR,
                    rel,
                    "题目文件路径应形如 grade-6-vol-1/unit-7.yaml（README / ADR 0002 §8）",
                    "schema.path",
                )
            )
        else:
            for field_name, expected in (
                ("grade", int(match.group("grade"))),
                ("volume", int(match.group("volume"))),
                ("unit", int(match.group("unit"))),
            ):
                if getattr(bank, field_name) != expected:
                    repo.load_errors.append(
                        Issue(
                            Severity.ERROR,
                            rel,
                            f"文件头 {field_name}={getattr(bank, field_name)} 与路径不符（应为 {expected}）",
                            "schema.path",
                        )
                    )

        material_ids = bank.material_ids()
        for material in bank.materials:
            if material.id in repo.materials:
                repo.load_errors.append(
                    Issue(Severity.ERROR, rel, f"材料 id 重复：{material.id}", "material.duplicate")
                )
            repo.materials[material.id] = material

        for question in bank.questions:
            location = f"{rel}#{question.id}"
            for field_name, expected in (
                ("grade", bank.grade),
                ("volume", bank.volume),
                ("unit", bank.unit),
            ):
                if getattr(question, field_name) != expected:
                    repo.load_errors.append(
                        Issue(
                            Severity.ERROR,
                            location,
                            f"题目 {field_name}={getattr(question, field_name)} 与文件头 "
                            f"{expected} 不一致（同一文件只能装一个单元的题）",
                            "schema.scope-mismatch",
                        )
                    )
            if question.id in seen_ids:
                repo.load_errors.append(
                    Issue(
                        Severity.ERROR,
                        location,
                        f"题目 id 重复：{question.id}（另一处在 {seen_ids[question.id]}）",
                        "id.duplicate",
                    )
                )
            else:
                seen_ids[question.id] = location

            if question.material_id and question.material_id not in material_ids:
                repo.load_errors.append(
                    Issue(
                        Severity.ERROR,
                        location,
                        f"material_id {question.material_id!r} 在本文件 materials 里找不到",
                        "material.dangling",
                    )
                )

            repo.loaded.append(LoadedQuestion(question=question, path=path, rel=rel))

        used_materials = {q.material_id for q in bank.questions if q.material_id}
        for material in bank.materials:
            if material.id not in used_materials:
                repo.load_errors.append(
                    Issue(
                        Severity.WARNING,
                        rel,
                        f"材料 {material.id}（{material.title or '无标题'}）没有任何题目引用",
                        "material.unused",
                    )
                )


def _build_index(repo: Repository) -> None:
    repo.index.clear()
    for item in repo.loaded:
        question = item.question
        key: IndexKey = (
            question.grade,
            question.volume,
            question.unit,
            question.type_code,
            question.review_status.value,
        )
        repo.index.setdefault(key, []).append(item)
