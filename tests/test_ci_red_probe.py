"""临时文件：仅用于验证 CI 会因测试失败而变红，验证完立刻 revert。"""


def test_ci_must_go_red() -> None:
    assert False, "CI 红/绿可控验证：这条断言故意失败"
