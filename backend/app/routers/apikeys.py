"""开放 API 密钥管理（docs/12 P2）：用户自助创建/撤销；明文 token 仅在创建响应出现一次。

token 格式 ds_<32hex>；库中只存 sha256 散列（token 本身 128bit 熵，无需加盐）。
"""
import hashlib
import secrets
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..models import ApiKey, User
from .deps import audit, get_current_user, get_db

router = APIRouter(prefix="/api/apikeys", tags=["apikeys"])


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode("ascii")).hexdigest()


class KeyIn(BaseModel):
    name: str = Field("", max_length=64)


@router.get("")
def list_keys(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = (db.query(ApiKey).filter_by(user_id=user.id)
            .order_by(ApiKey.id.desc()).all())
    return {"items": [{"id": k.id, "name": k.name, "prefix": k.prefix,
                       "status": k.status, "created_at": k.created_at,
                       "last_used_at": k.last_used_at} for k in rows]}


@router.post("")
def create_key(body: KeyIn, user: User = Depends(get_current_user),
               db: Session = Depends(get_db)):
    if db.query(ApiKey).filter_by(user_id=user.id).count() >= 10:
        raise HTTPException(400, "每个用户最多 10 个 API Key，请先删除不用的")
    token = "ds_" + secrets.token_hex(16)
    k = ApiKey(user_id=user.id, name=body.name.strip() or "default",
               prefix=token[:10], key_hash=_hash(token))
    db.add(k)
    db.commit()
    audit(db, user, "apikey.create", k.prefix, k.name)
    return {"id": k.id, "token": token, "prefix": k.prefix,
            "tip": "明文仅此一次返回，请妥善保存"}


@router.delete("/{kid}")
def revoke_key(kid: int, user: User = Depends(get_current_user),
               db: Session = Depends(get_db)):
    k = db.get(ApiKey, kid)
    if not k or k.user_id != user.id:
        raise HTTPException(404, "密钥不存在")
    prefix = k.prefix
    db.delete(k)
    db.commit()
    audit(db, user, "apikey.revoke", prefix, "已撤销")
    return {"ok": True}


def user_by_apikey(token: str, db: Session) -> User | None:
    """X-API-Key → 用户；命中记录最近使用时间（节流：60s 内只写一次）。"""
    if not token or not token.startswith("ds_"):
        return None
    k = db.query(ApiKey).filter_by(key_hash=_hash(token.strip())).first()
    if not k or k.status != "active":
        return None
    user = db.get(User, k.user_id)
    if not user or user.status != "active":
        return None
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    if not k.last_used_at or (now - k.last_used_at).total_seconds() > 60:
        k.last_used_at = now
        db.commit()
    return user
