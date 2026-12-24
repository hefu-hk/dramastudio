"""合富宝 OAuth 令牌静态加密；secret.key 不变即可兼容历史明文记录。"""
import base64
import hashlib
import json

from cryptography.fernet import Fernet, InvalidToken

from .config import get_secret


def _fernet() -> Fernet:
    key = base64.urlsafe_b64encode(hashlib.sha256(get_secret()).digest())
    return Fernet(key)


def dump_token(bundle: dict | None) -> dict:
    if not bundle:
        return {}
    raw = json.dumps(bundle, ensure_ascii=False, separators=(",", ":")).encode()
    return {"_encrypted": _fernet().encrypt(raw).decode("ascii")}


def load_token(stored: dict | None) -> dict:
    if not stored:
        return {}
    encrypted = stored.get("_encrypted")
    if not encrypted:
        return dict(stored)
    try:
        value = json.loads(_fernet().decrypt(encrypted.encode("ascii")))
        return value if isinstance(value, dict) else {}
    except (InvalidToken, ValueError, TypeError):
        return {}


def encrypt_text(value: str) -> str:
    return "enc:v1:" + _fernet().encrypt(value.encode("utf-8")).decode("ascii") if value else ""


def decrypt_text(value: str) -> str:
    if not value or not value.startswith("enc:v1:"):
        return value or ""
    try:
        return _fernet().decrypt(value[7:].encode("ascii")).decode("utf-8")
    except (InvalidToken, ValueError, TypeError):
        return ""
