"""试卷改卷：手动删题 + 同知识点换一题（feature 005）。

纯逻辑层，不碰 Word / OOXML（AGENTS.md 硬规则 1），也不改 `build_paper` 的组卷与配比语义。
删题不删空大题（拒绝删大题最后 1 题）；换题只改原位小题与材料列表，`seed` 原样保留。
"""

from __future__ import annotations

from teacher_tiku.assembly.numbering import chinese_number
from teacher_tiku.data.repository import Repository
from teacher_tiku.models.paper import Paper, PaperBlock, PaperMaterial, PaperSection
from teacher_tiku.models.paper import Question as PaperQuestion
from teacher_tiku.selection.replacement import (
    choose_replacement,
    locate_question,
)


class PaperEditError(RuntimeError):
    """改卷失败；消息本身就是给老师看的中文说明，原卷保持不变。"""


def delete_question(paper: Paper, number: int) -> Paper:
    """删除第 `number` 题：全卷连续重编号、重算总分、只保留仍被引用的材料。"""
    target_section, _ = locate_question(paper, number)
    if len(target_section.questions) == 1:
        raise PaperEditError(
            f"第 {number} 题是「{target_section.title}」大题的最后一道题，"
            f"每道大题至少保留 1 道题，不能删除。原卷没有改动。"
        )

    next_number = 0
    new_sections: list[PaperSection] = []
    for section in paper.sections:
        if section is target_section:
            kept = [
                question for question in section.questions if question.number != number
            ]
        else:
            kept = list(section.questions)
        renumbered: list[PaperQuestion] = []
        number_map: dict[int, int] = {}
        for question in kept:
            next_number += 1
            number_map[question.number] = next_number
            renumbered.append(question.model_copy(update={"number": next_number}))
        materials = _rebuild_materials(kept, section.materials)
        blocks = _blocks_after_delete(section.blocks, number_map, renumbered)
        new_sections.append(
            PaperSection(
                number=section.number,
                title=section.title,
                instruction=section.instruction,
                materials=materials,
                blocks=blocks,
                questions=renumbered,
            )
        )
    return _validated_paper(paper, _renumber_blocks(new_sections))


def replace_question(repo: Repository, paper: Paper, number: int) -> Paper:
    """把第 `number` 题原位换成同知识点的另一道题，并维护阅读材料。"""
    target_section, target = locate_question(paper, number)
    candidate = choose_replacement(repo, paper=paper, question_number=number)

    replacement = _paper_question_from_bank(repo, candidate, number=target.number)
    material_pool = {material.id: material for material in target_section.materials}
    if replacement.material_id and replacement.material_id not in material_pool:
        bank_material = repo.materials.get(replacement.material_id)
        if bank_material is None:
            raise PaperEditError(
                "换上的题目引用的阅读材料在现有题目里找不到，"
                "为避免材料悬空，原卷没有改动。"
            )
        material_pool[replacement.material_id] = PaperMaterial(
            id=bank_material.id, title=bank_material.title, body=bank_material.body
        )

    new_sections: list[PaperSection] = []
    for section in paper.sections:
        if section is target_section:
            questions = [
                replacement if question.number == number else question
                for question in section.questions
            ]
            for question in questions:
                if question.material_id and question.material_id not in material_pool:
                    bank_material = repo.materials.get(question.material_id)
                    if bank_material is None:
                        raise PaperEditError(
                            "本部分有小题引用的阅读材料在现有题目里找不到，"
                            "为避免材料悬空，原卷没有改动。"
                        )
                    material_pool[question.material_id] = PaperMaterial(
                        id=bank_material.id,
                        title=bank_material.title,
                        body=bank_material.body,
                    )
            materials = _rebuild_materials(questions, list(material_pool.values()))
            new_sections.append(
                PaperSection(
                    number=section.number,
                    title=section.title,
                    instruction=section.instruction,
                    materials=materials,
                    blocks=_blocks_with_rescored_questions(section.blocks, questions),
                    questions=questions,
                )
            )
        else:
            new_sections.append(section)

    source_ids = [
        question.source_id
        for section in new_sections
        for question in section.questions
        if question.source_id
    ]
    if len(source_ids) != len(set(source_ids)):
        raise PaperEditError("换题后全卷出现了重复题目，为避免重复出题，原卷没有改动。")
    return _validated_paper(paper, new_sections)


def _validated_paper(paper: Paper, sections: list[PaperSection]) -> Paper:
    total_score = round(
        sum(question.score for section in sections for question in section.questions),
        2,
    )
    updated = paper.model_copy(
        update={"sections": sections, "total_score": total_score}
    )
    # 让 PaperSection / Paper 的校验器真实跑一遍（材料不悬空、至少 1 题）。
    return Paper.model_validate(updated.model_dump())


def _paper_question_from_bank(
    repo: Repository, bank_question, *, number: int
) -> PaperQuestion:
    spec = repo.question_types.get(bank_question.type_code)
    if spec is None:
        raise PaperEditError("换上的题目题型信息不完整，暂时不能换题；原卷没有改动。")
    return PaperQuestion(
        number=number,
        stem=bank_question.stem,
        answer=bank_question.answer,
        explanation=bank_question.explanation,
        question_type=spec.name,
        answer_area=spec.answer_area,
        score=float(bank_question.score),
        type_code=bank_question.type_code,
        options=bank_question.options_for_display(),
        source_id=bank_question.id,
        material_id=bank_question.material_id,
        answer_blanks=list(bank_question.answer_blanks),
        pinyin_hints=list(bank_question.pinyin_hints),
    )


def _blocks_after_delete(
    blocks: list[PaperBlock],
    number_map: dict[int, int],
    renumbered: list[PaperQuestion],
) -> list[PaperBlock]:
    """删题后同步大题：小题号按重排映射更新、重算分值；整题删空的大题移除。"""
    if not blocks:
        return []
    score_by_number = {question.number: question.score for question in renumbered}
    updated: list[PaperBlock] = []
    for block in blocks:
        numbers = [
            number_map[number]
            for number in block.question_numbers
            if number in number_map
        ]
        if not numbers:
            continue
        updated.append(
            block.model_copy(
                update={
                    "question_numbers": numbers,
                    "score": round(sum(score_by_number[n] for n in numbers), 2),
                }
            )
        )
    return updated


def _blocks_with_rescored_questions(
    blocks: list[PaperBlock], questions: list[PaperQuestion]
) -> list[PaperBlock]:
    """换题后同步大题分值（题号不变；换上的同题型/同分题仍属于原大题）。"""
    if not blocks:
        return []
    score_by_number = {question.number: question.score for question in questions}
    return [
        block.model_copy(
            update={
                "score": round(
                    sum(
                        score_by_number[n]
                        for n in block.question_numbers
                        if n in score_by_number
                    ),
                    2,
                )
            }
        )
        for block in blocks
    ]


def _renumber_blocks(sections: list[PaperSection]) -> list[PaperSection]:
    """全卷大题中文序号连续（删空一个大题后，后续大题重新从 一 起连续编号）。"""
    if not any(section.blocks for section in sections):
        return sections
    counter = 0
    result: list[PaperSection] = []
    for section in sections:
        if not section.blocks:
            result.append(section)
            continue
        renumbered: list[PaperBlock] = []
        for block in section.blocks:
            counter += 1
            renumbered.append(
                block.model_copy(update={"number": chinese_number(counter)})
            )
        result.append(section.model_copy(update={"blocks": renumbered}))
    return result


def _rebuild_materials(
    questions: list[PaperQuestion], existing_materials: list[PaperMaterial]
) -> list[PaperMaterial]:
    """只保留仍被本部分小题引用的材料，按首次引用顺序、同一 id 只留一份。"""
    by_id = {material.id: material for material in existing_materials}
    ordered: list[PaperMaterial] = []
    seen: set[str] = set()
    for question in questions:
        material_id = question.material_id
        if not material_id or material_id in seen:
            continue
        material = by_id.get(material_id)
        if material is None:
            raise PaperEditError(
                "小题引用的阅读材料在卷面数据里找不到，为避免材料悬空，原卷没有改动。"
            )
        ordered.append(material)
        seen.add(material_id)
    return ordered
