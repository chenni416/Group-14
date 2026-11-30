"""branch 名稱解析任務編號"""

import pytest

from app.integrations.github.branch import parse_task_code


@pytest.mark.parametrize(
    ("branch", "code"),
    [
        ("feat/S221-planning-split", "S-221"),
        ("fix/S3011-login-error", "S-3011"),
        ("chore/s105-cleanup", "S-105"),
        ("feat/S221", "S-221"),
        ("hotfix/S7-x", "S-7"),
        ("docs/readme", None),
        ("main", None),
        ("S221-no-prefix", None),
        ("feat/S221x-typo", None),
        ("feat/nested/S221-x", None),
    ],
)
def test_parse_task_code(branch: str, code: str | None) -> None:
    assert parse_task_code(branch) == code
