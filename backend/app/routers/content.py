"""落地页受控文案：四语公开只读与平台管理员维护。"""
import hashlib
import json

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..models import ContentBlock, User
from .deps import audit, get_db, require_admin

router = APIRouter(prefix="/api", tags=["content"])
LANGUAGES = ("zh", "en", "ja", "ko")
FIELDS = {
    "chip": 240,
    "title_line_1": 240,
    "title_line_2": 240,
    "subtitle": 1000,
    "note": 500,
    "seo_title": 240,
    "seo_social_title": 240,
    "seo_description": 600,
}


def get_content(db: Session, key: str, language: str = "zh") -> dict:
    row = (db.query(ContentBlock)
           .filter(ContentBlock.key == key, ContentBlock.language == language,
                   ContentBlock.enabled.is_(True)).first())
    return dict(row.content or {}) if row else {}


def get_home_content(db: Session, language: str = "zh") -> dict:
    return get_content(db, "home-hero", language)


def get_enterprise_content(db: Session, language: str = "zh") -> dict:
    return get_content(db, "enterprise-page", language)


def _validate(content: dict) -> dict:
    if not isinstance(content, dict):
        raise HTTPException(400, "内容必须是 JSON 对象")
    result = {}
    for key, maximum in FIELDS.items():
        value = content.get(key)
        if value is None or value == "":
            continue
        if not isinstance(value, str) or len(value.strip()) > maximum:
            raise HTTPException(400, f"字段 {key} 须为不超过 {maximum} 字的文本")
        result[key] = value.strip()
    return result


@router.get("/public/content/home-hero")
def public_home_content(response: Response, lang: str = "zh",
                        db: Session = Depends(get_db)):
    if lang not in LANGUAGES:
        raise HTTPException(400, "lang 仅支持 zh/en/ja/ko")
    content = get_home_content(db, lang)
    if not content:
        raise HTTPException(404, "使用内置文案")
    response.headers["Cache-Control"] = "public, max-age=30, stale-while-revalidate=300"
    response.headers["ETag"] = '"' + hashlib.sha256(
        json.dumps(content, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()[:32] + '"'
    return {"key": "home-hero", "language": lang, "content": content}


@router.get("/admin/content/home-hero")
def admin_home_content(user: User = Depends(require_admin), db: Session = Depends(get_db)):
    rows = (db.query(ContentBlock).filter(ContentBlock.key == "home-hero")
            .order_by(ContentBlock.language).all())
    return {"items": [row.to_dict() for row in rows]}


class ContentUpdate(BaseModel):
    language: str
    content: dict
    enabled: bool = True


@router.put("/admin/content/home-hero")
def save_home_content(body: ContentUpdate, request: Request,
                      user: User = Depends(require_admin), db: Session = Depends(get_db)):
    if body.language not in LANGUAGES:
        raise HTTPException(400, "language 仅支持 zh/en/ja/ko")
    content = _validate(body.content)
    if body.enabled and not content:
        raise HTTPException(400, "至少填写一项，或停用自定义内容恢复内置文案")
    row = (db.query(ContentBlock)
           .filter(ContentBlock.key == "home-hero", ContentBlock.language == body.language)
           .first())
    if not row:
        row = ContentBlock(key="home-hero", language=body.language)
        db.add(row)
    row.content = content
    row.enabled = body.enabled
    row.updated_by = user.username
    db.commit()
    db.refresh(row)
    audit(db, user, "admin.content_update", "home-hero", body.language,
          request.client.host if request and request.client else "")
    return row.to_dict()


@router.get("/public/content/enterprise-page")
def public_enterprise_content(response: Response, lang: str = "zh",
                              db: Session = Depends(get_db)):
    if lang not in LANGUAGES:
        raise HTTPException(400, "lang 仅支持 zh/en/ja/ko")
    content = get_enterprise_content(db, lang)
    if not content:
        raise HTTPException(404, "使用内置文案")
    response.headers["Cache-Control"] = "public, max-age=30, stale-while-revalidate=300"
    response.headers["ETag"] = '"' + hashlib.sha256(
        json.dumps(content, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()[:32] + '"'
    return {"key": "enterprise-page", "language": lang, "content": content}


@router.get("/admin/content/enterprise-page")
def admin_enterprise_content(user: User = Depends(require_admin), db: Session = Depends(get_db)):
    rows = (db.query(ContentBlock).filter(ContentBlock.key == "enterprise-page")
            .order_by(ContentBlock.language).all())
    return {"items": [row.to_dict() for row in rows]}


@router.put("/admin/content/enterprise-page")
def save_enterprise_content(body: ContentUpdate, request: Request,
                            user: User = Depends(require_admin), db: Session = Depends(get_db)):
    if body.language not in LANGUAGES:
        raise HTTPException(400, "lang 仅支持 zh/en/ja/ko")
    content = _validate(body.content)
    if body.enabled and not content:
        raise HTTPException(400, "至少填写一项，或停用自定义内容恢复内置文案")
    row = (db.query(ContentBlock)
           .filter(ContentBlock.key == "enterprise-page", ContentBlock.language == body.language)
           .first())
    if not row:
        row = ContentBlock(key="enterprise-page", language=body.language)
        db.add(row)
    row.content = content
    row.enabled = body.enabled
    row.updated_by = user.username
    db.commit()
    db.refresh(row)
    audit(db, user, "admin.content_update", "enterprise-page", body.language,
          request.client.host if request and request.client else "")
    return row.to_dict()
