"""GitHub webhook 的簽章驗證（app/integrations/github/webhook.py）"""

from app.integrations.github.webhook import sign, verify_signature

SECRET = "whsec-test"
BODY = b'{"zen":"Keep it logically awesome."}'


def test_signature_matches_github_format() -> None:
    # GitHub 文件的範例：secret "It's a Secret to Everybody"、內容 "Hello, World!"
    expected = "sha256=757107ea0eb2509fc211221cce984b8a37570b6d7586c22c46f4379c8b043e17"
    assert sign("It's a Secret to Everybody", b"Hello, World!") == expected


def test_valid_signature_passes() -> None:
    assert verify_signature(SECRET, BODY, sign(SECRET, BODY))


def test_invalid_signatures_fail() -> None:
    assert not verify_signature(SECRET, BODY, sign("other-secret", BODY))
    assert not verify_signature(SECRET, BODY + b" ", sign(SECRET, BODY))
    assert not verify_signature(SECRET, BODY, None)
    assert not verify_signature(SECRET, BODY, sign(SECRET, BODY).removeprefix("sha256="))


def test_missing_secret_always_fails() -> None:
    assert not verify_signature("", BODY, sign("", BODY))
