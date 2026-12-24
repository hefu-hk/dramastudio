"""平台示例素材：公开只读配置、管理员媒体上传与四语内容维护。"""
import hashlib
import json
import re
import uuid

from fastapi import APIRouter, Depends, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..config import DATA_DIR
from ..models import ContentBlock, User
from ..uploads import check_upload_rate, read_upload, valid_media
from .deps import audit, get_db, require_admin

router = APIRouter(prefix="/api", tags=["asset-samples"])
LANGUAGES = ("zh", "en", "ja", "ko")
SAMPLE_DIR = DATA_DIR / "public_samples"
_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,31}")
_FILENAME = re.compile(r"[a-f0-9]{32}\.(?:jpg|png|webp|mp4|mp3|wav)")
_MIME = {".jpg": "image/jpeg", ".png": "image/png", ".webp": "image/webp",
         ".mp4": "video/mp4", ".mp3": "audio/mpeg", ".wav": "audio/wav"}
_KIND = {".jpg": "image", ".png": "image", ".webp": "image",
         ".mp4": "video", ".mp3": "audio", ".wav": "audio"}


def _media_url(value: str, field: str = "src") -> str:
    value = (value or "").strip()
    if value.startswith("/samples/"):
        name = value.removeprefix("/samples/")
        if re.fullmatch(r"[A-Za-z0-9_.-]+", name) and ".." not in name:
            return value
    if value.startswith("/api/public/samples/") and _FILENAME.fullmatch(
            value.removeprefix("/api/public/samples/")):
        return value
    raise HTTPException(400, f"{field} 必须是内置或后台上传的素材地址")


def _validate(content: dict) -> dict:
    if not isinstance(content, dict) or not isinstance(content.get("items"), list):
        raise HTTPException(400, "内容必须包含 items 数组")
    if len(content["items"]) > 20:
        raise HTTPException(400, "平台示例最多 20 个")
    items = []
    seen = set()
    for raw in content["items"]:
        if not isinstance(raw, dict):
            raise HTTPException(400, "示例项格式无效")
        sid = str(raw.get("id") or "").strip()
        kind = str(raw.get("kind") or "").strip()
        if not _ID.fullmatch(sid) or sid in seen:
            raise HTTPException(400, "示例 ID 为空、重复或格式无效")
        if kind not in ("image", "video", "audio"):
            raise HTTPException(400, "示例类型只能是 image / video / audio")
        seen.add(sid)
        enabled = raw.get("enabled", True)
        if not isinstance(enabled, bool):
            raise HTTPException(400, "enabled 必须是布尔值")
        title = str(raw.get("title") or "").strip()
        text = str(raw.get("input") or "").strip()
        if enabled and (not title or len(title) > 120 or not text or len(text) > 20000):
            raise HTTPException(400, "启用示例必须填写标题和创作内容，且标题不超过 120 字")
        items.append({"id": sid, "kind": kind, "src": _media_url(str(raw.get("src") or "")),
                      "poster": _media_url(str(raw.get("poster") or ""), "poster")
                      if raw.get("poster") else "", "title": title, "input": text,
                      "enabled": enabled})
    return {"items": items}


@router.get("/public/content/asset-samples")
def public_samples(lang: str = "zh", response: Response = None,
                   db: Session = Depends(get_db)):
    if lang not in LANGUAGES:
        raise HTTPException(400, "lang 仅支持 zh/en/ja/ko")
    row = (db.query(ContentBlock).filter_by(key="asset-samples", language=lang,
                                            enabled=True).first())
    if not row:
        raise HTTPException(404, "使用内置示例")
    content = _validate(dict(row.content or {}))
    response.headers["Cache-Control"] = "public, max-age=30, stale-while-revalidate=300"
    response.headers["ETag"] = '"' + hashlib.sha256(
        json.dumps(content, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()[:32] + '"'
    return {"key": "asset-samples", "language": lang, "content": content}


@router.get("/public/samples/{filename}")
def public_sample_media(filename: str):
    if not _FILENAME.fullmatch(filename):
        raise HTTPException(404, "示例文件不存在")
    path = SAMPLE_DIR / filename
    if not path.is_file():
        raise HTTPException(404, "示例文件不存在")
    return FileResponse(path, media_type=_MIME[path.suffix],
                        headers={"Cache-Control": "public, max-age=86400"})


@router.get("/admin/asset-samples")
def admin_samples(user: User = Depends(require_admin), db: Session = Depends(get_db)):
    rows = (db.query(ContentBlock).filter_by(key="asset-samples")
            .order_by(ContentBlock.language).all())
    return {"items": [row.to_dict() for row in rows]}


class SamplesUpdate(BaseModel):
    language: str
    content: dict
    enabled: bool = True


@router.put("/admin/asset-samples")
def save_samples(body: SamplesUpdate, request: Request,
                 user: User = Depends(require_admin), db: Session = Depends(get_db)):
    if body.language not in LANGUAGES:
        raise HTTPException(400, "language 仅支持 zh/en/ja/ko")
    content = _validate(body.content) if body.enabled else {"items": []}
    if body.enabled and not content["items"]:
        raise HTTPException(400, "至少保留一个示例，或恢复内置示例")
    row = (db.query(ContentBlock).filter_by(key="asset-samples", language=body.language)
           .first())
    if not row:
        row = ContentBlock(key="asset-samples", language=body.language)
        db.add(row)
    row.content = content
    row.enabled = body.enabled
    row.updated_by = user.username
    db.commit()
    audit(db, user, "admin.samples_update", "asset-samples", body.language,
          request.client.host if request and request.client else "")
    return row.to_dict()


@router.post("/admin/asset-samples/upload")
async def upload_sample(file: UploadFile, user: User = Depends(require_admin),
                        db: Session = Depends(get_db)):
    ext = "." + (file.filename or "").lower().rsplit(".", 1)[-1] if "." in (file.filename or "") else ""
    if ext == ".jpeg":
        ext = ".jpg"
    if ext not in _MIME:
        raise HTTPException(400, "仅支持 jpg / png / webp / mp4 / mp3 / wav")
    check_upload_rate(user.id)
    data = await read_upload(file, 50 * 1024 * 1024)
    if not valid_media(data, ext):
        raise HTTPException(400, "文件内容与扩展名不符或格式已损坏")
    SAMPLE_DIR.mkdir(parents=True, exist_ok=True)
    filename = uuid.uuid4().hex + ext
    (SAMPLE_DIR / filename).write_bytes(data)
    audit(db, user, "admin.samples_upload", filename, file.filename or "")
    return {"src": "/api/public/samples/" + filename, "kind": _KIND[ext]}
