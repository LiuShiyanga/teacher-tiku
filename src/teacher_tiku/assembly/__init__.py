"""组卷：题量 / 配比 / 分值 / 难度 → `Paper`。

feature 001 只有「固定样例试卷」这一条固定顺序的组卷路径，没有筛选与配比。
"""

from __future__ import annotations

from teacher_tiku.assembly.sample import assemble_sample_paper

__all__ = ["assemble_sample_paper"]
