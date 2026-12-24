from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..models import Project, Script, User
from .deps import (create_job, get_current_user, get_db, own_episode, resolve_org)

router = APIRouter(prefix="/api", tags=["scripts"])


class ScriptSave(BaseModel):
    content: str = ""


class ScriptGen(BaseModel):
    idea: str = ""
    genre: str = ""
    style_hint: str = ""
    language: str = ""       # 剧本语言：zh（默认）/ en / ja / ko …（出海本地化）
    structure: str = ""      # 爆款结构模板 key（script_gen.STRUCTURES，空=默认节奏）


@router.get("/episodes/{eid}/script")
def get_script(eid: int, all: bool = False,
               user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    own_episode(db, user, eid)
    q = (db.query(Script).filter(Script.episode_id == eid)
         .order_by(Script.version.desc()))
    if all:
        return [s.to_dict() for s in q.all()]
    s = q.first()
    return s.to_dict() if s else {"episode_id": eid, "version": 0, "content": "",
                                  "source": "", "id": None, "created_at": None}


@router.put("/episodes/{eid}/script")
def save_script(eid: int, body: ScriptSave,
                user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    own_episode(db, user, eid)
    if not body.content.strip():
        raise HTTPException(400, "剧本内容不能为空")
    last = (db.query(Script).filter(Script.episode_id == eid)
            .order_by(Script.version.desc()).first())
    s = Script(episode_id=eid, version=(last.version + 1) if last else 1,
               content=body.content, source="user")
    db.add(s)
    db.commit()
    db.refresh(s)
    return s.to_dict()


@router.post("/episodes/{eid}/script/generate")
def generate_script(eid: int, body: ScriptGen,
                    user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    from ..services.script_gen import STRUCTURES
    if body.structure and body.structure not in STRUCTURES:
        raise HTTPException(400, "structure 只能是：" + " / ".join(k for k in STRUCTURES if k))
    e = own_episode(db, user, eid)
    org = resolve_org(db, user, db.get(Project, e.project_id))
    job = create_job(db, "gen_script",
                     {"episode_id": eid, "idea": body.idea, "genre": body.genre,
                      "style_hint": body.style_hint, "language": body.language,
                      "structure": body.structure},
                     org_id=org, user_id=user.id)
    return {"job_id": job.id}
