"""整集合成：镜头片段（视频或静帧 + 音轨对齐 + 可选字幕烧制 + 镜头音效）→ concat → 可选 BGM 混音。
规格由剧集 settings 决定：aspect 横竖屏、bgm 背景音乐与音量、subtitle 字幕样式。
分段编码互不依赖，用线程池并行（ffmpeg 为子进程，GIL 无影响；docs/12 P3 并行合成）。"""
import io
import os
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PIL import Image, ImageDraw

from ..config import DATA_DIR
from ..ffutil import run_ffmpeg
from ..fonts import find_font
from ..models import Asset, Episode, Shot
from .media import save_asset

_ASPECTS = {"16:9": (1280, 720), "9:16": (720, 1280), "1:1": (960, 960)}
_SUB_SIZES = {"小": 24, "中": 32, "大": 42}


def _asset_abs(session, asset_id: int | None) -> str | None:
    if not asset_id:
        return None
    a = session.get(Asset, asset_id)
    if not a:
        return None
    p = DATA_DIR / a.path
    return str(p) if p.exists() else None


def _wrap_cjk(text: str, per_line: int, max_lines: int = 2) -> list[str]:
    """CJK 按字数折行（含少量 ASCII 时近似按显示宽折行）。"""
    lines, line, width = [], "", 0
    for ch in text:
        w = 1 if ord(ch) < 128 else 2          # 全角按 2 个半角宽
        if width + w > per_line * 2:
            lines.append(line)
            line, width = "", 0
            if len(lines) >= max_lines:
                return lines
        line += ch
        width += w
    if line:
        lines.append(line)
    return lines[:max_lines]


def _ai_label_png(w: int) -> bytes:
    """右上角「AI 生成」合规角标（半透明黑底白字，任意画面可辨识；docs/12 P1-2）。"""
    font_px = max(14, int(w * 0.021))
    font = find_font(font_px)
    text = "AI 生成"
    tmp = Image.new("RGBA", (10, 10))
    d = ImageDraw.Draw(tmp)
    bbox = d.textbbox((0, 0), text, font=font)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    pad_x, pad_y = int(font_px * 0.55), int(font_px * 0.32)
    img = Image.new("RGBA", (tw + pad_x * 2, th + pad_y * 2), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([0, 0, img.width - 1, img.height - 1],
                        radius=int(font_px * 0.45), fill=(0, 0, 0, 120))
    d.text((pad_x - bbox[0], pad_y - bbox[1]), text, font=font, fill=(255, 255, 255, 235))
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def _subtitle_png(text: str, speaker: str, w: int, h: int, cfg: dict) -> bytes:
    """渲染整宽字幕条 PNG（透明底 + 半透明黑框 + 白字），overlay 到画面底部。"""
    font_px = int(_SUB_SIZES.get(cfg.get("size", "中"), 32) * w / 1280)
    font = find_font(max(16, font_px))
    if cfg.get("with_speaker", True) and speaker:
        text = f"{speaker}：{text}"
    lines = _wrap_cjk(text, per_line=max(10, int(w * 1.9 / font_px / 2)))
    line_h = int(font_px * 1.45)
    pad = int(font_px * 0.55)
    box_h = len(lines) * line_h + pad * 2
    img = Image.new("RGBA", (w, box_h), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([0, 0, w - 1, box_h - 1], radius=int(font_px * 0.35),
                        fill=(0, 0, 0, 165))
    y = pad
    for ln in lines:
        tw = d.textlength(ln, font=font)
        d.text(((w - tw) / 2, y), ln, font=font, fill=(255, 255, 255, 240))
        y += line_h
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _title_card_png(w: int, h: int, lines: list[str], sub: str = "") -> bytes:
    """片头/片尾标题卡：深底渐变 + 居中文字（PIL，字体走 fonts.find_font）。"""
    img = Image.new("RGB", (w, h), (14, 18, 26))
    d = ImageDraw.Draw(img)
    # 上下渐变光晕
    for y in range(h):
        t = y / h
        c = (int(14 + 16 * (1 - t)), int(18 + 20 * (1 - t)), int(26 + 30 * (1 - t)))
        d.line([(0, y), (w, y)], fill=c)
    big = find_font(max(28, int(w * 0.052)))
    small = find_font(max(16, int(w * 0.024)))
    total = len(lines) * int(big.size * 1.5) + (int(small.size * 2) if sub else 0)
    y = (h - total) / 2
    for ln in lines:
        tw = d.textlength(ln, font=big)
        d.text(((w - tw) / 2, y), ln, font=big, fill=(238, 242, 248))
        y += big.size * 1.5
    if sub:
        tw = d.textlength(sub, font=small)
        d.text(((w - tw) / 2, y + small.size), sub, font=small, fill=(139, 152, 169))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _card_segment(session, td: Path, idx: str, w: int, h: int, vf: str,
                  lines: list[str], sub: str = "", dur: float = 2.5) -> Path:
    """标题卡→2.5s 视频段（静帧淡入）。"""
    png = td / f"card_{idx}.png"
    png.write_bytes(_title_card_png(w, h, lines, sub))
    seg = td / f"seg_{idx}.mp4"
    fade = max(0.0, dur - 0.4)
    run_ffmpeg(["-loop", "1", "-i", str(png),
                "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo",
                "-t", f"{dur:.2f}",
                "-map", "0:v", "-map", "1:a", "-shortest",
                "-vf", vf + f",fade=t=in:st=0:d=0.4,fade=t=out:st={fade:.2f}:d=0.4,format=yuv420p",
                "-c:v", "libx264", "-preset", "veryfast",
                "-c:a", "aac", "-ar", "44100", "-ac", "2", str(seg)], timeout=120)
    return seg


def compose_episode(session, payload: dict) -> dict:
    episode = session.get(Episode, payload["episode_id"])
    if not episode:
        raise ValueError("剧集不存在")
    settings: dict = episode.settings or {}
    preview = bool(payload.get("preview") or payload.get("workflow") == "draft")
    aspect = payload.get("aspect") or settings.get("aspect") or "16:9"
    if aspect not in _ASPECTS:
        aspect = "16:9"
    w, h = _ASPECTS[aspect]
    vf = (f"scale={w}:{h}:force_original_aspect_ratio=decrease,"
          f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,fps=24")
    sub_cfg = settings.get("subtitle") or {}
    sub_on = bool(sub_cfg.get("enabled"))
    margin = int(h * 0.06)

    all_shots = (session.query(Shot).filter_by(episode_id=episode.id)
                 .order_by(Shot.seq, Shot.id).all())
    shots = [s for s in all_shots if s.enabled]
    if not shots:
        raise ValueError("没有启用中的分镜（时间线上可能全部被停用），请先启用镜头")

    # 片头/片尾标题卡（settings.intro_card / outro_card，测试轮新增）
    proj = None
    from ..models import Project as _P
    proj = session.get(_P, episode.project_id)
    project_title = (proj.title if proj else "") or ""
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        seg_paths = []
        jobs_args: list[tuple[Path, list[str]]] = []
        sfx_count = 0
        if settings.get("intro_card"):
            seg_paths.append(_card_segment(
                session, td, "intro", w, h, vf,
                [project_title, episode.title or ""],
                sub="DramaStudio 出品"))
        for i, shot in enumerate(shots):
            video = _asset_abs(session, shot.video_asset_id)
            image = _asset_abs(session, shot.image_asset_id)
            audio = _asset_abs(session, shot.audio_asset_id)
            sfx = _asset_abs(session, shot.sfx_asset_id)
            if not (video or image):
                raise ValueError(f"第{shot.seq}镜还没有任何画面（未生图也未生视频），"
                                 "请先在「制作」页完成该镜头")
            dur = max(1.0, float(shot.duration_sec or 4))
            seg = td / f"seg_{i:03d}.mp4"
            args: list[str] = []
            if video:
                args += ["-i", video]
            else:
                args += ["-loop", "1", "-i", image]
            if audio:
                args += ["-i", audio]
            else:
                args += ["-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo"]
            next_idx = 2
            sfx_idx = None
            if sfx:
                args += ["-i", sfx]
                sfx_idx = next_idx
                next_idx += 1
                sfx_count += 1
            sub_idx = None
            if sub_on and (shot.dialogue or "").strip():
                sub_png = td / f"sub_{i:03d}.png"
                sub_png.write_bytes(_subtitle_png(
                    shot.dialogue.strip(), shot.speaker, w, h, sub_cfg))
                args += ["-i", str(sub_png)]
                sub_idx = next_idx
                next_idx += 1
            # 视频链：缩放补边 → 字幕 overlay（如有）→ yuv420p
            vchain = f"[0:v]{vf}"
            if sub_idx is not None:
                vchain += f"[b];[b][{sub_idx}:v]overlay=x=0:y=H-h-{margin}"
            vchain += ",format=yuv420p[v]"
            # 音频链：配音（或静音底）+ 镜头音效 amix；apad 保证按 -t 对齐镜头时长
            if sfx_idx is not None:
                achain = (f"[1:a]aresample=44100,apad[a0];"
                          f"[{sfx_idx}:a]aresample=44100,apad[a1];"
                          f"[a0][a1]amix=inputs=2:duration=first:normalize=0[a]")
            else:
                achain = "[1:a]aresample=44100,apad[a]"
            args += ["-filter_complex", f"{vchain};{achain}",
                     "-map", "[v]", "-map", "[a]"]
            args += ["-t", f"{dur:.2f}", "-c:v", "libx264", "-preset", "veryfast",
                     "-c:a", "aac", "-ar", "44100", "-ac", "2", str(seg)]
            jobs_args.append((seg, args))
            seg_paths.append(seg)

        # 分段编码互不依赖 → 线程池并行（单段超时不变，任一失败整体失败并落 Job 错误）
        def _encode(item):
            seg_path, seg_args = item
            run_ffmpeg(seg_args, timeout=180)

        workers = min(4, os.cpu_count() or 2)
        with ThreadPoolExecutor(max_workers=workers) as pool:
            list(pool.map(_encode, jobs_args))

        if settings.get("outro_card"):
            seg_paths.append(_card_segment(
                session, td, "outro", w, h, vf,
                ["剧终", project_title],
                sub="DramaStudio · 合富剧创"))

        lst = td / "list.txt"
        lst.write_text("\n".join(f"file '{p}'" for p in seg_paths), encoding="utf-8")
        final = td / "final.mp4"
        run_ffmpeg(["-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", str(final)],
                   timeout=180)

        # BGM 混音：循环铺满整片、按 settings.bgm_volume 混到原音轨上
        bgm_id = settings.get("bgm_asset_id")
        bgm = _asset_abs(session, int(bgm_id)) if bgm_id else None
        bgm_vol = float(settings.get("bgm_volume", 0.35))
        if bgm:
            mixed = td / "mixed.mp4"
            try:
                mix = (f"[0:a]aresample=44100[a0];"
                       f"[1:a]aresample=44100,volume={bgm_vol:.2f}[bg];"
                       f"[a0][bg]amix=inputs=2:duration=first:normalize=0[a]")
                run_ffmpeg(["-i", str(final), "-stream_loop", "-1", "-i", bgm,
                            "-filter_complex", mix, "-map", "0:v", "-map", "[a]",
                            "-c:v", "copy", "-c:a", "aac", "-ar", "44100", "-ac", "2",
                            str(mixed)], timeout=180)
            except RuntimeError:
                mix = (f"[0:a]aresample=44100[a0];"
                       f"[1:a]aresample=44100,volume={bgm_vol:.2f}[bg];"
                       f"[a0][bg]amix=inputs=2:duration=first[a]")
                run_ffmpeg(["-i", str(final), "-stream_loop", "-1", "-i", bgm,
                            "-filter_complex", mix, "-map", "0:v", "-map", "[a]",
                            "-c:v", "copy", "-c:a", "aac", "-ar", "44100", "-ac", "2",
                            str(mixed)], timeout=180)
            final = mixed

        # 后处理（docs/12 P1-2，单次重编码完成）：
        # ai_label=成片右上角「AI 生成」合规角标（默认开，国内监管要求）；
        # loudnorm=整集响度归一到 -14 LUFS（平台推荐音量，默认开）。
        ai_label = settings.get("ai_label", True) is not False
        loudnorm_on = settings.get("loudnorm", True) is not False
        if ai_label or loudnorm_on:
            post = td / "post.mp4"
            vpart = "[0:v]format=yuv420p[v]"
            apart = "[0:a]anull[a]"
            extra_in: list[str] = []
            if ai_label:
                badge = td / "ai_label.png"
                badge.write_bytes(_ai_label_png(w))
                vpart = "[0:v][1:v]overlay=W-w-12:12,format=yuv420p[v]"
                extra_in = ["-i", str(badge)]
            if loudnorm_on:
                apart = "[0:a]loudnorm=I=-14:TP=-1.5:LRA=11,aresample=44100[a]"
            run_ffmpeg(["-i", str(final), *extra_in, "-filter_complex",
                        f"{vpart};{apart}", "-map", "[v]", "-map", "[a]",
                        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
                        "-c:a", "aac", "-ar", "44100", "-ac", "2", str(post)],
                       timeout=300)
            final = post

        data = final.read_bytes()

    from .delivery import shot_snapshot, timeline_signature
    total = sum(max(1.0, float(s.duration_sec or 4)) for s in shots)
    asset = save_asset(session, kind="video", data=data, ext=".mp4",
                       episode_id=episode.id,
                       meta={"export": True, "preview": preview,
                             "segments": len(seg_paths),
                             "aspect": aspect, "duration_sec": round(total, 1),
                             "subtitle": sub_on, "bgm_asset_id": bgm_id or None,
                             "ai_label": ai_label, "loudnorm": loudnorm_on,
                             "sfx": sfx_count,
                             "source_hash": timeline_signature(shots),
                             "shot_versions": shot_snapshot(shots),
                             "review_approved": sum(s.review_status == "approved" for s in shots),
                             "skipped_disabled": len(all_shots) - len(shots),
                             "composed_at": int(time.time() * 1000)})
    from ..security import signed_asset_url
    episode.status = "draft" if preview else "done"
    return {"asset_id": asset.id, "url": signed_asset_url(asset.id),
            "segments": len(seg_paths), "aspect": aspect,
            "ai_label": ai_label, "loudnorm": loudnorm_on}
