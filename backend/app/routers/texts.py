"""文案工坊：创作类型列表、生成任务、产物 CRUD（归属项目，创作者隔离）。"""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..models import Project, TextAsset, User
from .deps import (create_job, get_current_user, get_db, own_project, resolve_org)
from ..services.text_gen import _KINDS

router = APIRouter(prefix="/api", tags=["texts"])


class TextGenIn(BaseModel):
    kind: str
    input: str = ""
    language: str = "zh"
    episode_id: int | None = None
    web_search: bool = False


class TextIn(BaseModel):
    kind: str = "note"
    title: str = ""
    content: str = Field(min_length=1)
    language: str = "zh"


@router.get("/text-kinds")
def list_kinds(user: User = Depends(get_current_user)):
    """可用创作类型（前端渲染下拉）。"""
    return {"kinds": list(_KINDS.keys())}


@router.get("/projects/{pid}/texts")
def list_texts(pid: int, kind: str = "", page: int = 1, page_size: int = 20,
               user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    own_project(db, user, pid)
    page, page_size = max(1, page), min(100, max(1, page_size))
    q = db.query(TextAsset).filter(TextAsset.project_id == pid)
    if kind:
        q = q.filter(TextAsset.kind == kind)
    total = q.count()
    rows = (q.order_by(TextAsset.id.desc())
            .offset((page - 1) * page_size).limit(page_size).all())
    return {"items": [t.to_dict() for t in rows], "total": total,
            "page": page, "page_size": page_size}


@router.post("/projects/{pid}/texts/generate")
def generate_text(pid: int, body: TextGenIn,
                  user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    p = own_project(db, user, pid)
    org = resolve_org(db, user, p)
    return {"job_id": create_job(db, "gen_text",
        {"project_id": pid, "kind": body.kind, "input": body.input,
         "language": body.language, "episode_id": body.episode_id,
         "web_search": body.web_search},
        org_id=org, user_id=user.id).id}


@router.post("/projects/{pid}/texts")
def create_text(pid: int, body: TextIn,
                user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """手动保存一段文案（如自己写的或外部工具产出）。"""
    own_project(db, user, pid)
    t = TextAsset(project_id=pid, kind=body.kind, title=body.title[:256],
             content=body.content, language=body.language, user_id=user.id)
    db.add(t)
    db.commit()
    db.refresh(t)
    return t.to_dict()


@router.patch("/texts/{tid}")
def patch_text(tid: int, body: dict,
               user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    t = db.get(TextAsset, tid)
    if not t:
        raise HTTPException(404, "文案不存在")
    own_project(db, user, t.project_id)
    for k in ("title", "content"):
        if isinstance(body.get(k), str) and body[k].strip():
            setattr(t, k, body[k].strip()[:100000])
    db.commit()
    return t.to_dict()


@router.delete("/texts/{tid}")
def delete_text(tid: int, user: User = Depends(get_current_user),
                db: Session = Depends(get_db)):
    t = db.get(TextAsset, tid)
    if not t:
        raise HTTPException(404, "文案不存在")
    own_project(db, user, t.project_id)
    db.delete(t)
    db.commit()
    return {"ok": True}
