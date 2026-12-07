"""GitHub webhook 的簽章驗證。

GitHub 以 App 設定的 Webhook secret 對「原始 request body」計算 HMAC SHA-256，放在 X-Hub-Signature-256 標頭
（格式 `sha256=<hex>`）。驗證必須用收到的原始位元組，不能用解析後再序列化的 JSON。
"""

import hashlib
import hmac

PREFIX = "sha256="


def sign(secret: str, body: bytes) -> str:
    """產生 X-Hub-Signature-256 的值（測試也用這個產生正確的簽章）"""
    return PREFIX + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def verify_signature(secret: str, body: bytes, header: str | None) -> bool:
    """secret 沒設定、標頭缺少或格式不對，一律視為驗證失敗"""
    if not secret or not header or not header.startswith(PREFIX):
        return False
    return hmac.compare_digest(sign(secret, body), header)
