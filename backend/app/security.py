"""口令散列、主会话与用途限定的短期票据（标准库实现）。"""
import hashlib
import hmac
import os
import time
from urllib.parse import urlencode

from .config import get_secret

_ITER = 600_000
_LEGACY_ITER = 120_000
_TTL = 7 * 24 * 3600


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, _ITER)
    return f"pbkdf2_sha256${_ITER}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        parts = stored.split("$")
        if len(parts) == 4 and parts[0] == "pbkdf2_sha256":
            iterations, salt_hex, digest_hex = int(parts[1]), parts[2], parts[3]
        else:
            iterations, (salt_hex, digest_hex) = _LEGACY_ITER, parts
        digest = hashlib.pbkdf2_hmac(
            "sha256", password.encode(), bytes.fromhex(salt_hex), iterations)
        return hmac.compare_digest(digest.hex(), digest_hex)
    except (ValueError, TypeError):
        return False


def _signature(value: str) -> str:
    return hmac.new(get_secret(), value.encode(), hashlib.sha256).hexdigest()


def issue_token(uid: int, session_version: int = 0) -> str:
    exp = int(time.time()) + _TTL
    return f"{uid}.{exp}.{session_version}.{_signature(f'{uid}.{exp}.{session_version}')}"


def parse_session_token(token: str) -> tuple[int, int | None] | None:
    try:
        parts = token.split(".")
        if len(parts) == 3:
            uid_s, exp_s, sig = parts
            version = None
            expected = _signature(f"{uid_s}.{exp_s}")
        elif len(parts) == 4:
            uid_s, exp_s, version_s, sig = parts
            version = int(version_s)
            expected = _signature(f"{uid_s}.{exp_s}.{version}")
        else:
            return None
        uid, exp = int(uid_s), int(exp_s)
    except (ValueError, TypeError):
        return None
    if exp < time.time() or not hmac.compare_digest(sig, expected):
        return None
    return uid, version


def parse_token(token: str) -> int | None:
    parsed = parse_session_token(token)
    return parsed[0] if parsed else None


def issue_scoped_token(uid: int, scope: str, ttl: int = 600) -> str:
    exp = int(time.time()) + ttl
    return f"{uid}.{exp}.{_signature(f'{scope}.{uid}.{exp}')}"


def parse_scoped_token(token: str, scope: str) -> int | None:
    return _parse_scoped_token(token, scope)


def _parse_scoped_token(token: str, scope: str) -> int | None:
    try:
        uid_s, exp_s, sig = token.split(".")
        uid, exp = int(uid_s), int(exp_s)
        expected = _signature(f"{scope}.{uid}.{exp}") if scope != "session" else _signature(f"{uid}.{exp}")
    except (ValueError, TypeError):
        return None
    if exp < time.time() or not hmac.compare_digest(sig, expected):
        return None
    return uid


def sign_asset(aid: int, exp: int) -> str:
    return hmac.new(get_secret(), f"asset.{aid}.{exp}".encode(),
                    hashlib.sha256).hexdigest()[:32]


def verify_asset_sig(aid: int, exp: int, sig: str) -> bool:
    try:
        return exp >= time.time() and hmac.compare_digest(sig, sign_asset(aid, exp))
    except (ValueError, TypeError):
        return False


def signed_asset_url(aid: int, ttl: int = 3600) -> str:
    exp = int(time.time()) + ttl
    query = urlencode({"expires": exp, "sig": sign_asset(aid, exp)})
    return f"/api/assets/{aid}/file?{query}"
