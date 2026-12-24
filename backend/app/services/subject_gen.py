"""剧本主体识别：异步提取角色/场景/道具，并按项目+类型+名称幂等合并。"""
import json
import re

from ..gateway import GatewayError, get_gateway_for_payload
from ..models import Character, Episode, Project, Script

SUBJECT_KINDS = {"character", "scene", "prop"}
_KIND_LABEL = {"character": "角色", "scene": "场景", "prop": "道具"}

_SYSTEM = (
    "你是短剧美术与角色统筹。[TASK:subjects] 从剧本识别创作所需的全部主体。"
    "只输出 JSON 数组，不要代码块或解释。每项字段："
    '{"kind":"character|scene|prop","name":"主体名称",'
    '"description":"外观、材质、时代与氛围设定",'
    '"image_prompt":"可用于生成主体参考图的详细中文提示词"}。'
    "kind 只能是 character（有台词或明确行动的人物）、scene（拍摄地点）、prop（推动剧情的关键道具）；"
    "不要收录旁白、路人泛称或一次性无意义物品。同类型同名只出现一次。"
)


def _extract_json_array(text: str) -> list:
    text = re.sub(r"```(?:json)?|```", "", text or "").strip()
    try:
        value = json.loads(text)
        if isinstance(value, list):
            return value
    except (TypeError, ValueError):
        pass
    start, end = text.find("["), text.rfind("]")
    if 0 <= start < end:
        try:
            value = json.loads(text[start:end + 1])
            if isinstance(value, list):
                return value
        except (TypeError, ValueError):
            pass
    return []


def extract_subjects(session, payload: dict) -> dict:
    episode = session.get(Episode, payload["episode_id"])
    if not episode:
        raise ValueError("剧集不存在")
    script = (session.query(Script).filter_by(episode_id=episode.id)
              .order_by(Script.version.desc()).first())
    if not script or not script.content.strip():
        raise ValueError("请先保存剧本，再识别主体")
    project = session.get(Project, episode.project_id)
    style = (project.style or "").strip() if project else ""
    user = f"项目画风：{style or '未指定'}\n剧本正文：\n{script.content}"
    raw = get_gateway_for_payload(session, payload).chat([
        {"role": "system", "content": _SYSTEM},
        {"role": "user", "content": user},
    ])
    items = _extract_json_array(raw)
    if not items:
        raise GatewayError(f"主体识别 JSON 解析失败，模型返回：{raw[:300]}")

    created = updated = 0
    subjects = []
    seen = set()
    for item in items:
        if not isinstance(item, dict):
            continue
        kind = str(item.get("kind") or "").strip().lower()
        name = str(item.get("name") or "").strip()[:64]
        if kind not in SUBJECT_KINDS or not name or (kind, name) in seen:
            continue
        seen.add((kind, name))
        description = str(item.get("description") or "").strip()
        image_prompt = str(item.get("image_prompt") or "").strip()
        subject = (session.query(Character)
                   .filter(Character.project_id == episode.project_id,
                           Character.kind == kind, Character.name == name)
                   .order_by(Character.id).first())
        if not subject:
            subject = Character(project_id=episode.project_id, kind=kind, name=name,
                                description=description, image_prompt=image_prompt)
            session.add(subject)
            session.flush()
            created += 1
        else:
            changed = False
            if not (subject.description or "").strip() and description:
                subject.description = description
                changed = True
            if not (subject.image_prompt or "").strip() and image_prompt:
                subject.image_prompt = image_prompt
                changed = True
            updated += int(changed)
        subjects.append(subject)
    if not subjects:
        raise GatewayError("主体识别结果为空，请检查剧本或重试")
    return {"created": created, "updated": updated, "count": len(subjects),
            "subjects": [s.to_dict() for s in subjects]}


def subject_label(kind: str) -> str:
    return _KIND_LABEL.get(kind, "主体")
