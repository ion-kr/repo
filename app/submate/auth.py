"""비밀번호 해시와 로그인 토큰. 비밀번호 원문은 저장하지 않는다 (기획서 12)."""

from __future__ import annotations

import hashlib
import hmac
import secrets

SCRYPT_PARAMS = {"n": 2**14, "r": 8, "p": 1}
KEY_LENGTH = 32


def hash_password(password: str, salt: str | None = None) -> tuple[str, str]:
    salt_hex = salt or secrets.token_hex(16)
    digest = hashlib.scrypt(
        password.encode("utf-8"), salt=bytes.fromhex(salt_hex), dklen=KEY_LENGTH, **SCRYPT_PARAMS
    )
    return salt_hex, digest.hex()


def verify_password(password: str, salt: str, expected_hash: str) -> bool:
    _, actual = hash_password(password, salt)
    return hmac.compare_digest(actual, expected_hash)


def new_token() -> str:
    return secrets.token_urlsafe(32)
