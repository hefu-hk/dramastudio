"""源剧集 → 多语言版本：本地化剧本/台词，复用现有媒体与主体关系。"""
import json
import re

from ..gateway import GatewayError, get_gateway_for_payload
from ..models import (Comment, Episode, Script, Shot, ShotReference, ShotSubject)
from . import moderation

_SYSTEM = """你是短剧出海本地化编辑。[TASK:localization] 把源剧集适配为目标语言市场。
只输出 JSON 对象，不要代码块或解释，格式：
{"script":"完整本地化剧本","shots":[{"seq":1,"speaker":"源角色名","dialogue":"本地化台词"}]}
要求：保留场次顺序、镜号、角色名和剧情事实；台词自然口语化，考虑文化语境与字幕长度；
script 使用目标语言，speaker 必须保留源角色名，shots 与输入镜头一一对应，无台词用空串。"""


def _extract_object(raw: str) -> dict:
    text = re.sub(r"```(?:json)?|```", "", raw).strip()
    try:
        value = json.loads(text)
        if isinstance(value, dict):
            return value
    except Exception:
        pass
    start, end = text.find("{"), text.rfind("}")
    if 0 <= start < end:
        try:
            value = json.loads(text[start:end + 1])
            if isinstance(value, dict):
                return value
        except Exception:
            pass
    return {}


def _copy_shots(session, origin: Episode, target: Episode, localized: list[dict]) -> dict:
    by_seq = {int(x.get("seq")): x for x in localized
              if isinstance(x, dict) and str(x.get("seq") or "").isdigit()}
    old = session.query(Shot).filter_by(episode_id=target.id).all()
    old_ids = [s.id for s in old]
    if old_ids:
        session.query(Comment).filter(Comment.shot_id.in_(old_ids)).delete(synchronize_session=False)
        session.query(ShotReference).filter(ShotReference.shot_id.in_(old_ids)).delete(synchronize_session=False)
        session.query(ShotSubject).filter(ShotSubject.shot_id.in_(old_ids)).delete(synchronize_session=False)
        session.query(Shot).filter(Shot.id.in_(old_ids)).delete(synchronize_session=False)
        session.flush()
    warnings = []
    reused = {"images": 0, "videos": 0, "sfx": 0, "references": 0}
    sources = (session.query(Shot).filter_by(episode_id=origin.id)
               .order_by(Shot.seq, Shot.id).all())
    for source in sources:
        localized_shot = by_seq.get(source.seq, {})
        dialogue = str(localized_shot.get("dialogue") or "").strip()
        if (source.dialogue or "").strip() and not dialogue:
            warnings.append(f"第{source.seq}镜台词未本地化，已留空等待人工补写")
        speaker = source.speaker
        shot = Shot(episode_id=target.id, source_shot_id=source.id, seq=source.seq,
            scene_no=source.scene_no, shot_type=source.shot_type,
            description=source.description, speaker=speaker, dialogue=dialogue,
            duration_sec=source.duration_sec, camera=source.camera, emotion=source.emotion,
            negative_prompt=source.negative_prompt, seed=source.seed, enabled=source.enabled,
            image_mode=source.image_mode, image_prompt=source.image_prompt,
            video_mode=source.video_mode, video_prompt=source.video_prompt,
            image_asset_id=source.image_asset_id, video_asset_id=source.video_asset_id,
            sfx_asset_id=source.sfx_asset_id, ref_video_asset_id=source.ref_video_asset_id)
        session.add(shot)
        session.flush()
        reused["images"] += bool(source.image_asset_id)
        reused["videos"] += bool(source.video_asset_id)
        reused["sfx"] += bool(source.sfx_asset_id)
        for link in session.query(ShotSubject).filter_by(shot_id=source.id).all():
            session.add(ShotSubject(shot_id=shot.id, subject_id=link.subject_id))
        for reference in session.query(ShotReference).filter_by(shot_id=source.id).all():
            session.add(ShotReference(shot_id=shot.id, asset_id=reference.asset_id,
                                      usage=reference.usage))
            reused["references"] += 1
    session.flush()
    return {"shots": len(sources), "tts_pending": sum(bool((s.dialogue or "").strip()) for s in sources),
            "reused": reused, "warnings": warnings}


def localize_episode(session, payload: dict) -> dict:
    target = session.get(Episode, payload["episode_id"])
    origin = session.get(Episode, payload["origin_episode_id"])
    if not target or not origin:
        raise ValueError("本地化剧集不存在")
    try:
        source_script = (session.query(Script).filter_by(episode_id=origin.id)
                         .order_by(Script.version.desc()).first())
        if not source_script or not source_script.content.strip():
            raise ValueError("源剧集还没有剧本，无法创建语言版本")
        source_shots = (session.query(Shot).filter_by(episode_id=origin.id)
                        .order_by(Shot.seq, Shot.id).all())
        if not source_shots:
            raise ValueError("源剧集还没有分镜，无法复用镜头资产")
        language = payload["language"]
        input_data = {"language": language, "script": source_script.content,
                      "shots": [{"seq": s.seq, "speaker": s.speaker, "dialogue": s.dialogue}
                                for s in source_shots]}
        raw = get_gateway_for_payload(session, payload).chat([
            {"role": "system", "content": _SYSTEM},
            {"role": "user", "content": "输入数据：\n" + json.dumps(input_data, ensure_ascii=False)}])
        localized = _extract_object(raw)
        script_content = str(localized.get("script") or "").strip()
        if not script_content:
            raise GatewayError("本地化结果缺少剧本，请重试")
        last = (session.query(Script).filter_by(episode_id=target.id)
                .order_by(Script.version.desc()).first())
        script = Script(episode_id=target.id, version=(last.version + 1) if last else 1,
                        content=script_content, source="ai")
        session.add(script)
        session.flush()
        result = _copy_shots(session, origin, target, localized.get("shots") or [])
        result.update({"episode_id": target.id, "script_id": script.id,
                       "chars": len(script_content), "language": language})
        moderation.moderate(session, payload, script_content,
                            f"本地化剧本 剧集{target.id} v{script.version}", result)
        target.localization_status = "ready"
        target.status = "draft"
        return result
    except Exception:
        target.localization_status = "failed"
        session.commit()
        raise
