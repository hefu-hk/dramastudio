"""本地交付文件与镜头版本签名，不调用模型。"""
import csv
import hashlib
import io
import json

from ..models import Comment, Episode, Project, Shot


def ordered_shots(session, episode_id: int) -> list[Shot]:
    return (session.query(Shot).filter_by(episode_id=episode_id, enabled=True)
            .order_by(Shot.seq, Shot.id).all())


def shot_snapshot(shots: list[Shot]) -> list[dict]:
    return [{"shot_id": s.id, "seq": s.seq, "image_asset_id": s.image_asset_id,
             "video_asset_id": s.video_asset_id, "audio_asset_id": s.audio_asset_id,
             "duration_sec": s.duration_sec, "review_status": s.review_status,
             "approved_asset_id": s.approved_asset_id} for s in shots]


def timeline_signature(shots: list[Shot]) -> str:
    payload = json.dumps(shot_snapshot(shots), ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(payload.encode()).hexdigest()


def _timecode(seconds: float, vtt: bool = False) -> str:
    milliseconds = max(0, round(seconds * 1000))
    hours, milliseconds = divmod(milliseconds, 3600000)
    minutes, milliseconds = divmod(milliseconds, 60000)
    secs, milliseconds = divmod(milliseconds, 1000)
    separator = "." if vtt else ","
    return f"{hours:02d}:{minutes:02d}:{secs:02d}{separator}{milliseconds:03d}"


def subtitles(shots: list[Shot], vtt: bool = False, with_speaker: bool = True) -> str:
    lines = ["WEBVTT"] if vtt else []
    start = 0.0
    index = 1
    for shot in shots:
        duration = max(1.0, float(shot.duration_sec or 4))
        dialogue = (shot.dialogue or "").strip()
        if dialogue:
            if with_speaker and (shot.speaker or "").strip():
                dialogue = f"{shot.speaker.strip()}：{dialogue}"
            if not vtt:
                lines.append(str(index))
            lines += [f"{_timecode(start, vtt)} --> {_timecode(start + duration, vtt)}",
                      dialogue, ""]
            index += 1
        start += duration
    return "\n".join(lines).strip() + "\n"


def _csv_safe(value) -> str:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return str(value)
    text = str(value or "")
    if text.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + text
    return text


def shot_list_csv(shots: list[Shot]) -> str:
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(["镜号", "场次", "景别", "运镜", "画面描述", "角色", "台词",
                     "时长秒", "审阅状态", "当前画面资产ID"])
    for shot in shots:
        writer.writerow([_csv_safe(x) for x in (shot.seq, shot.scene_no, shot.shot_type,
            shot.camera, shot.description, shot.speaker, shot.dialogue, shot.duration_sec,
            shot.review_status, shot.image_asset_id or shot.video_asset_id or "")])
    return out.getvalue()


def review_report(session, episode: Episode, shots: list[Shot]) -> str:
    project = session.get(Project, episode.project_id)
    project_title = project.title if project else ""
    rows = [f"# {project_title} · {episode.title} · 审阅报告", "",
            f"语言：{episode.language or 'zh'}", f"启用镜头：{len(shots)}",
            f"已通过：{sum(s.review_status == 'approved' for s in shots)}", ""]
    comments = (session.query(Comment).filter(Comment.shot_id.in_([s.id for s in shots] or [0]))
                .order_by(Comment.shot_id, Comment.id).all())
    by_shot = {}
    for comment in comments:
        by_shot.setdefault(comment.shot_id, []).append(comment)
    for shot in shots:
        rows += [f"## 镜 {shot.seq}", f"- 状态：{shot.review_status}",
                 f"- 画面：{shot.description or '—'}",
                 f"- 台词：{shot.speaker}：{shot.dialogue or '—'}",
                 f"- 时长：{shot.duration_sec} 秒",
                 f"- 批准画面资产 ID：{shot.approved_asset_id or '—'}"]
        for comment in by_shot.get(shot.id, []):
            rows.append(f"- 评论（{comment.username}）：{comment.content}")
        rows.append("")
    return "\n".join(rows)
