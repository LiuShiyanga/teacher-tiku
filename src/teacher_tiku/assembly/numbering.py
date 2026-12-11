"""大题序号：数字 → 中文数字（「一」「十」「十二」「二十」）。

组卷（样例卷与真卷）共用同一份实现：序号是卷面文本，口径必须一致。
"""

from __future__ import annotations

_CN_DIGITS = "零一二三四五六七八九"


def chinese_number(value: int) -> str:
    """1 → 一，10 → 十，12 → 十二，20 → 二十。"""
    if value < 0:
        raise ValueError(f"大题序号不能是负数：{value}")
    if value < 10:
        return _CN_DIGITS[value]
    if value == 10:
        return "十"
    if value < 20:
        return "十" + _CN_DIGITS[value % 10]
    tens, ones = divmod(value, 10)
    if ones == 0:
        return _CN_DIGITS[tens] + "十"
    return _CN_DIGITS[tens] + "十" + _CN_DIGITS[ones]
