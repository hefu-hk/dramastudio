"""分镜生成：当前剧本 → 结构化分镜与主体关系 → 整体替换该剧集 shots。"""
import json
import re

from sqlalchemy import delete

from ..gateway import GatewayError, get_gateway_for_payload
from ..models import Character, Episode, Script, Shot, ShotReference, ShotSubject
from .media import live_video_duration

_SYSTEM = (
    "你是专业短剧分镜师。[TASK:storyboard] 把剧本拆解为可拍摄的分镜序列。"
    "只输出一个 JSON 数组（不要代码块、不要解释），每个元素字段：\n"
    '{"scene_no": 场次int, "shot_type": "远景|全景|中景|近景|特写|过肩", '
    '"camera_move": "固定|推近|拉远|左摇|右摇|上摇|下摇|跟随|环绕", '
    '"emotion": "该镜头台词情感：中性|平静|喜悦|愤怒|悲伤|惊讶|激动（无台词则中性）", '
    '"description": "画面描述（将作为AI生图prompt，含人物/动作/环境/光线，60字内）", '
    '"speaker": "角色名", "dialogue": "该镜头台词（无台词则为空串）", '
    '"subjects": [{"kind":"character|scene|prop","name":"本镜头实际出现的项目主体名"}], '
    '"duration_sec": 时长（只能取 5 或 10 秒，按台词长度选择）}\n'
    "要求：一场至少 1 个镜头、全集 6~15 个镜头、台词与剧本一致；subjects 只能引用给定主体库，"
    "角色说话时必须包含对应 character，场景和关键道具按画面实际出现情况列出。"
)

_CAMERAS = {"固定", "推近", "拉远", "左摇", "右摇", "上摇", "下摇", "跟随", "环绕"}


def _subject_map(session, project_id: int) -> dict[tuple[str, str], Character]:
    rows = (session.query(Character).filter(Character.project_id == project_id)
            .order_by(Character.id).all())
    return {(c.kind, c.name): c for c in rows}


def _add_subject_relation(session, shot: Shot, subject: Character) -> None:
    exists = (session.query(ShotSubject)
              .filter_by(shot_id=shot.id, subject_id=subject.id).first())
    if not exists:
        session.add(ShotSubject(shot_id=shot.id, subject_id=subject.id))


def generate_storyboard(session, payload: dict) -> dict:
    episode = session.get(Episode, payload["episode_id"])
    if not episode:
        raise ValueError("剧集不存在")
    script = (session.query(Script).filter_by(episode_id=episode.id)
              .order_by(Script.version.desc()).first())
    if not script or not script.content.strip():
        raise ValueError("当前剧集还没有剧本，请先撰写或用 AI 生成剧本")

    subjects = _subject_map(session, episode.project_id)
    user = "剧本正文：\n" + script.content
    if subjects:
        user += ("\n\n项目主体库（subjects 与 speaker 必须使用以下名称，不要自创主体）：\n"
                 + "\n".join(f"- {c.kind}｜{c.name}：{(c.description or '')[:60]}"
                             for c in subjects.values()))

    raw = get_gateway_for_payload(session, payload).chat([
        {"role": "system", "content": _SYSTEM},
        {"role": "user", "content": user}])
    items = _extract_json_array(raw)
    if not items:
        raise GatewayError(f"分镜 JSON 解析失败，模型返回：{raw[:300]}")

    old_ids = [row[0] for row in session.query(Shot.id).filter_by(episode_id=episode.id).all()]
    if old_ids:
        session.execute(delete(ShotReference).where(ShotReference.shot_id.in_(old_ids)))
        session.execute(delete(ShotSubject).where(ShotSubject.shot_id.in_(old_ids)))
    session.execute(delete(Shot).where(Shot.episode_id == episode.id))
    shots = []
    linked_count = 0
    for i, it in enumerate(items):
        if not isinstance(it, dict):
            continue
        try:
            dur = float(it.get("duration_sec") or 5)
        except (TypeError, ValueError):
            dur = 5.0
        camera = str(it.get("camera_move") or it.get("camera") or "固定").strip()[:16]
        speaker = str(it.get("speaker") or "").strip()[:64]
        shot = Shot(
            episode_id=episode.id, seq=i + 1,
            scene_no=int(it.get("scene_no") or (i // 3 + 1)),
            shot_type=str(it.get("shot_type") or "中景")[:16],
            camera=camera if camera in _CAMERAS else "固定",
            emotion=str(it.get("emotion") or "").strip()[:16],
            description=str(it.get("description") or it.get("desc") or "").strip()[:500],
            speaker=speaker,
            dialogue=str(it.get("dialogue") or it.get("line") or "").strip()[:500],
            duration_sec=float(live_video_duration(dur)),
        )
        session.add(shot)
        session.flush()
        linked = set()
        raw_subjects = it.get("subjects") or []
        if isinstance(raw_subjects, list):
            for value in raw_subjects:
                if not isinstance(value, dict):
                    continue
                key = (str(value.get("kind") or "").strip(),
                       str(value.get("name") or "").strip()[:64])
                subject = subjects.get(key)
                if subject and subject.id not in linked:
                    _add_subject_relation(session, shot, subject)
                    linked.add(subject.id)
        speaker_subject = subjects.get(("character", speaker))
        if speaker_subject and speaker_subject.id not in linked:
            _add_subject_relation(session, shot, speaker_subject)
            linked.add(speaker_subject.id)
        linked_count += len(linked)
        shots.append(shot)
    if not shots:
        raise GatewayError("分镜结果为空，请重试")
    session.flush()
    return {"count": len(shots), "subject_links": linked_count}


def _extract_json_array(text: str) -> list:
    text = re.sub(r"```(?:json)?|```", "", text).strip()
    try:
        v = json.loads(text)
        if isinstance(v, list):
            return v
    except Exception:
        pass
    i, j = text.find("["), text.rfind("]")
    if 0 <= i < j:
        try:
            v = json.loads(text[i:j + 1])
            if isinstance(v, list):
                return v
        except Exception:
            pass
    return []
