"""镜头媒体生成：生图 / 生视频 / 配音 / 角色参考图 / BGM → 落盘 Asset 并挂到 Shot。"""
import time
import uuid

from ..config import ASSETS_DIR, DATA_DIR, load_config
from ..gateway import get_gateway_for_payload, local_bgm_gateway
from ..models import Asset, Character, Episode, Project, Shot, ShotReference, ShotSubject
from ..security import sign_asset, signed_asset_url

_MIME = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
         ".mp4": "video/mp4", ".webm": "video/webm", ".webp": "image/webp",
         ".mp3": "audio/mpeg", ".wav": "audio/wav"}


def asset_path(relative: str):
    root = DATA_DIR.resolve()
    path = (root / relative).resolve()
    try:
        path.relative_to(root)
    except ValueError as e:
        raise ValueError("素材路径无效") from e
    return path


def save_asset(session, *, kind: str, data: bytes, ext: str,
               shot: Shot | None = None, episode_id: int | None = None,
               project_id: int | None = None, user_id: int | None = None,
               meta: dict | None = None) -> Asset:
    sub = {"image": "images", "video": "videos", "audio": "audios"}.get(kind, kind)
    if shot and not episode_id:
        episode_id = shot.episode_id
    if episode_id and not project_id:
        ep = session.get(Episode, episode_id)
        project_id = ep.project_id if ep else None
    ts = int(time.time() * 1000)
    nonce = uuid.uuid4().hex[:12]
    prefix = f"shot_{shot.id}" if shot else f"user_{user_id}" if user_id else f"ep_{episode_id or 'x'}"
    filename = f"{prefix}_{ts}_{nonce}{ext}"
    rel = f"assets/{sub}/{filename}"
    target = ASSETS_DIR / sub
    target.mkdir(parents=True, exist_ok=True)
    (target / filename).write_bytes(data)
    asset = Asset(kind=kind, path=rel, mime=_MIME.get(ext, "application/octet-stream"),
                  shot_id=shot.id if shot else None, episode_id=episode_id,
                  project_id=project_id, user_id=user_id, meta=meta or {})
    session.add(asset)
    session.flush()
    return asset


def _audio_ext(data: bytes) -> str:
    return ".wav" if data[:4] == b"RIFF" and data[8:12] == b"WAVE" else ".mp3"


def live_video_duration(value: float) -> int:
    try:
        seconds = float(value)
    except (TypeError, ValueError):
        seconds = 5.0
    return 5 if seconds <= 7.5 else 10


def _project_of_episode(session, episode_id: int) -> Project | None:
    ep = session.get(Episode, episode_id)
    return session.get(Project, ep.project_id) if ep else None


def _character_for_shot(session, shot: Shot) -> Character | None:
    """按台词角色名匹配项目角色库；场景/道具同名不会误注入音色。"""
    name = (shot.speaker or "").strip()
    if not name:
        return None
    proj = _project_of_episode(session, shot.episode_id)
    if not proj:
        return None
    return (session.query(Character)
            .filter(Character.project_id == proj.id, Character.name == name,
                    Character.kind == "character")
            .first())


def _subjects_for_shot(session, shot: Shot) -> list[Character]:
    rows = (session.query(Character).join(ShotSubject, ShotSubject.subject_id == Character.id)
            .filter(ShotSubject.shot_id == shot.id).order_by(ShotSubject.id).all())
    character = _character_for_shot(session, shot)
    if character and all(c.id != character.id for c in rows):
        rows.append(character)
    return rows


def suggested_subject_references(session, shot: Shot) -> list[dict]:
    """仅推荐本镜头关联且文件可用的主体图片，不扩散到整个项目素材库。"""
    existing = {row[0] for row in session.query(ShotReference.asset_id)
                .filter_by(shot_id=shot.id).all()}
    if shot.image_asset_id:
        existing.add(shot.image_asset_id)
    project = _project_of_episode(session, shot.episode_id)
    out = []
    for subject in _subjects_for_shot(session, shot):
        aid = subject.ref_image_asset_id
        if not aid or aid in existing:
            continue
        asset = session.get(Asset, aid)
        if (not asset or asset.kind != "image" or not project
                or asset.project_id != project.id):
            continue
        try:
            available = asset_path(asset.path).is_file()
        except ValueError:
            available = False
        if not available:
            continue
        existing.add(aid)
        out.append({**asset.to_dict(), "usage": "visual", "suggested": True,
                    "subject_id": subject.id, "subject_name": subject.name})
    return out


def resolve_image_reference_id(session, shot: Shot, mode: str) -> int | None:
    """生图最多使用一张视觉参考；文生图明确不用，强制参考模式缺图必须报错。"""
    if mode not in ("auto", "t2i", "i2i"):
        raise ValueError("生图方式只能是 auto / t2i / i2i")
    if mode == "t2i":
        return None
    rows = (session.query(ShotReference).filter_by(shot_id=shot.id)
            .order_by(ShotReference.id).all())
    visual = list(dict.fromkeys(r.asset_id for r in rows if r.usage == "visual"))
    if len(visual) > 1:
        raise ValueError("当前生图协议只支持一张视觉参考图，请移除多余参考")
    if visual:
        asset = session.get(Asset, visual[0])
        if not asset or asset.kind != "image" or not _read_asset_bytes(session, asset.id):
            raise ValueError("选择的视觉参考图不存在或文件不可读取，请重新选择")
        return asset.id
    for subject in _subjects_for_shot(session, shot):
        if subject.ref_image_asset_id and _read_asset_bytes(session, subject.ref_image_asset_id):
            return subject.ref_image_asset_id
    if mode == "i2i":
        raise ValueError("参考图生图需要一张视觉参考图，请添加参考或关联带参考图的主体")
    return None


def resolve_video_reference_ids(session, shot: Shot, mode: str) -> tuple[int | None, int | None]:
    """按真实 ID 解析 ext 已确认组合；额外视觉参考绝不静默只取第一张。"""
    if mode == "t2v":
        return None, None
    rows = (session.query(ShotReference).filter_by(shot_id=shot.id)
            .order_by(ShotReference.id).all())
    visual = [r.asset_id for r in rows if r.usage == "visual"]
    first = ([shot.image_asset_id] if shot.image_asset_id else [])
    first += [r.asset_id for r in rows if r.usage == "first_frame"]
    motion = [r.asset_id for r in rows if r.usage == "motion"]
    if shot.ref_video_asset_id:
        motion.append(shot.ref_video_asset_id)
    first = list(dict.fromkeys(x for x in first if x))
    motion = list(dict.fromkeys(x for x in motion if x))
    if visual:
        raise ValueError("当前视频协议仅支持一个首帧和可选一个动作参考视频；请移除额外图片参考，或改用文生视频")
    if len(first) > 1:
        raise ValueError("当前视频协议只支持一个首帧，请移除多余首帧参考")
    if motion and mode != "motion":
        raise ValueError("动作参考视频只能配合“动作控制”模式使用；请切换模式或移除参考视频")
    if len(motion) > 1:
        raise ValueError("当前视频协议只支持一个动作参考视频，请移除多余视频")
    return (first[0] if first else None), (motion[0] if motion else None)


def _read_asset_bytes(session, asset_id: int | None) -> bytes | None:
    if not asset_id:
        return None
    asset = session.get(Asset, asset_id)
    if not asset:
        return None
    p = DATA_DIR / asset.path
    return p.read_bytes() if p.exists() else None


def _shot_prompt(session, shot: Shot, character: Character | None = None,
                 video: bool = False) -> str:
    if video and (shot.video_prompt or "").strip():
        return shot.video_prompt.strip()
    if not video and (shot.image_prompt or "").strip():
        return shot.image_prompt.strip()
    from .subject_gen import subject_label
    style = ""
    proj = _project_of_episode(session, shot.episode_id)
    if proj:
        style = (proj.style or "").strip()
    parts = []
    subjects = _subjects_for_shot(session, shot)
    if not subjects and character is not None:
        subjects = [character]
    for subject in subjects:
        if (subject.description or "").strip():
            parts.append(f"{subject_label(subject.kind)}「{subject.name}」：{subject.description.strip()}")
    parts += [shot.description, f"{shot.shot_type}景别", "短剧剧集画面"]
    if style:
        parts.append(f"{style}风格")
    neg = (shot.negative_prompt or "").strip()
    if neg:
        parts.append(f"避免出现：{neg}")
    return "，".join(p for p in parts if p)


def _mark_producing(session, episode_id: int | None) -> None:
    if not episode_id:
        return
    ep = session.get(Episode, episode_id)
    if ep and ep.status == "draft":
        ep.status = "producing"


def gen_image_for_shot(session, payload: dict) -> dict:
    shot = session.get(Shot, payload["shot_id"])
    if not shot:
        raise ValueError("镜头不存在")
    gw = get_gateway_for_payload(session, payload)
    character = _character_for_shot(session, shot)
    prompt = _shot_prompt(session, shot, character)
    image_mode = payload.get("image_mode") or shot.image_mode or "auto"
    reference_id = resolve_image_reference_id(session, shot, image_mode)
    reference = session.get(Asset, reference_id) if reference_id else None
    ref_image = _read_asset_bytes(session, reference_id) if reference_id else None
    t0 = time.time()
    ab_alt = (payload.get("ab") == "alt")        # A/B 选优的备选任务：出图但不抢占镜头当前画面
    alt_model = None
    if ab_alt:
        alt_model = (load_config().get("image", {}) or {}).get("alt_model") or None
    ref_name = ((reference.meta or {}).get("filename") or reference.path.rsplit("/", 1)[-1]) if reference else ""
    data = gw.gen_image(prompt, load_config().get("image", {}).get("size"),
                        ref_image=ref_image, ref_name=ref_name,
                        seed=shot.seed, model=alt_model if ab_alt else None)
    meta = {"prompt": prompt, "mode": gw.mode, "ms": int((time.time() - t0) * 1000),
            "image_mode": image_mode, "reference_asset_id": reference_id,
            "ref_consistency": bool(ref_image) and getattr(gw, "supports_image_reference", True)}
    meta["ref_consistency_mode"] = "image" if meta["ref_consistency"] else "prompt_only"
    from . import moderation
    hits = moderation.moderate(session, payload, prompt, f"镜头{shot.seq} 生图 prompt")
    if hits:
        meta["moderation"] = hits
    if ab_alt:
        meta["ab"] = "alt"
        meta["alt_model"] = alt_model
    if character:
        meta["character_id"] = character.id
    asset = save_asset(session, kind="image", data=data, ext=".png", shot=shot, meta=meta)
    if not ab_alt:
        shot.image_asset_id = asset.id
    _mark_producing(session, shot.episode_id)
    return {"asset_id": asset.id, "url": signed_asset_url(asset.id), "ab": "alt" if ab_alt else "main"}


def gen_video_for_shot(session, payload: dict) -> dict:
    shot = session.get(Shot, payload["shot_id"])
    if not shot:
        raise ValueError("镜头不存在")
    gw = get_gateway_for_payload(session, payload)
    character = _character_for_shot(session, shot)
    prompt = _shot_prompt(session, shot, character, video=True)
    from . import moderation
    moderation_hits = moderation.moderate(
        session, payload, prompt, f"镜头{shot.seq} 生视频 prompt")
    # 生成方式：auto=有首帧且直链可用则图生，否则文生；t2v 明确不使用参考素材。
    v_mode = payload.get("v_mode") or shot.video_mode or "auto"
    first_frame_id, motion_id = resolve_video_reference_ids(session, shot, v_mode)
    image = _read_asset_bytes(session, first_frame_id)
    image_url = None
    pub = (load_config().get("video", {}).get("public_base_url") or "").rstrip("/")
    if v_mode != "t2v" and image is not None and pub and first_frame_id:
        exp = int(time.time()) + 2 * 3600
        image_url = (f"{pub}/api/assets/{first_frame_id}/public"
                     f"?expires={exp}&sig={sign_asset(first_frame_id, exp)}")
    if v_mode == "i2v" and not image_url:
        raise ValueError("图生视频需要镜头已生成画面或选择首帧，且部署配置了公网直链"
                         "（设置 → video.public_base_url）；请先生成图片或改用文生视频")
    ref_video_url = None
    if v_mode == "motion":
        if not image_url:
            raise ValueError("动作控制需要镜头先生成画面（作为角色首帧），且部署配置了公网直链")
        if not motion_id:
            raise ValueError("动作控制需要先在“添加参考”中选择一个动作参考视频")
        exp = int(time.time()) + 2 * 3600
        ref_video_url = (f"{pub}/api/assets/{motion_id}/public"
                         f"?expires={exp}&sig={sign_asset(motion_id, exp)}")
    # 画面比例按剧集合成设置透传（9:16 竖屏原生出片，避免合成阶段裁切）
    ep = session.get(Episode, shot.episode_id)
    aspect = ((ep.settings or {}).get("aspect") if ep and ep.settings else "") or ""
    ratio = aspect if aspect in ("16:9", "9:16", "1:1") else None
    requested_duration = float(shot.duration_sec or 5)
    seconds = live_video_duration(requested_duration) if gw.mode == "live" else requested_duration
    if gw.mode == "live":
        shot.duration_sec = float(seconds)
    t0 = time.time()
    camera = (shot.camera or "固定").strip() or "固定"
    character_asset_ref = (character.video_asset_ref or "") if character else ""
    data = gw.gen_video(image, prompt, seconds, camera=camera,
                        image_url=image_url, ratio=ratio, ref_video_url=ref_video_url,
                        character_asset_ref=character_asset_ref or None)
    asset = save_asset(session, kind="video", data=data, ext=".mp4", shot=shot,
                       meta={"prompt": prompt, "has_ref_image": bool(image_url),
                             "i2v_url": bool(image_url), "camera": camera,
                             "ratio": ratio, "v_mode": v_mode,
                             "motion": bool(ref_video_url),
                             "first_frame_asset_id": first_frame_id,
                             "motion_asset_id": motion_id,
                             "character_asset_ref": bool(character_asset_ref),
                             "requested_duration_sec": requested_duration,
                             "duration_sec": seconds,
                             "mode": gw.mode, "ms": int((time.time() - t0) * 1000),
                             **({"moderation": moderation_hits} if moderation_hits else {})})
    shot.video_asset_id = asset.id
    _mark_producing(session, shot.episode_id)
    return {"asset_id": asset.id, "url": signed_asset_url(asset.id)}


def gen_video_prompt_draft(session, payload: dict) -> dict:
    """AI 只返回提示词草稿，由用户确认后通过 PATCH 显式保存。"""
    shot = session.get(Shot, payload["shot_id"])
    if not shot:
        raise ValueError("镜头不存在")
    character = _character_for_shot(session, shot)
    base = _shot_prompt(session, shot, character)
    info = (f"镜号：{shot.seq}\n画面：{base}\n运镜：{shot.camera or '固定'}\n"
            f"时长：{shot.duration_sec or 5}秒\n现有提示词：{shot.video_prompt or '无'}")
    raw = get_gateway_for_payload(session, payload).chat([
        {"role": "system", "content": (
            "你是短剧视频提示词导演。[TASK:video_prompt] 根据镜头信息写可直接用于视频模型的提示词。"
            "只输出提示词正文，不要解释、引号或代码块。明确主体外观、动作、场景、光线、镜头运动和节奏，"
            "不要编造未提供的台词，不要把素材名称当作素材文件引用。")},
        {"role": "user", "content": "镜头信息：\n" + info},
    ])
    draft = (raw or "").strip()
    if not draft:
        raise ValueError("模型返回了空提示词，请重试")
    return {"shot_id": shot.id, "draft": draft[:20000]}


def gen_tts_for_shot(session, payload: dict) -> dict:
    shot = session.get(Shot, payload["shot_id"])
    if not shot:
        raise ValueError("镜头不存在")
    text = (shot.dialogue or "").strip()
    if not text:
        raise ValueError("该镜头没有台词，无需配音")
    gw = get_gateway_for_payload(session, payload)
    character = _character_for_shot(session, shot)
    voice = (character.voice or "").strip() if character else ""
    emotion = (shot.emotion or "").strip()
    t0 = time.time()
    data = gw.tts(text, voice or None, emotion)
    asset = save_asset(session, kind="audio", data=data, ext=_audio_ext(data), shot=shot,
                       meta={"text": text, "voice": voice or shot.speaker or "",
                             "emotion": emotion, "mode": gw.mode,
                             "ms": int((time.time() - t0) * 1000)})
    shot.audio_asset_id = asset.id
    _mark_producing(session, shot.episode_id)
    return {"asset_id": asset.id, "url": signed_asset_url(asset.id)}


def gen_character_image(session, payload: dict) -> dict:
    """主体参考图：优先使用可编辑 image_prompt，兼容原角色设定卡。"""
    character = session.get(Character, payload["character_id"])
    if not character:
        raise ValueError("主体不存在")
    gw = get_gateway_for_payload(session, payload)
    proj = session.get(Project, character.project_id)
    style = (proj.style or "").strip() if proj else ""
    if (character.image_prompt or "").strip():
        prompt = character.image_prompt.strip()
    else:
        framing = {"character": "正面半身像", "scene": "空镜全景", "prop": "单品展示"}.get(
            character.kind, "主体设定图")
        prompt = f"{character.kind}「{character.name}」设定图，{framing}，背景干净"
        if (character.description or "").strip():
            prompt += f"，{character.description.strip()}"
    if style:
        prompt += f"，{style}风格"
    t0 = time.time()
    data = gw.gen_image(prompt, load_config().get("image", {}).get("size"))
    asset = save_asset(session, kind="image", data=data, ext=".png",
                       project_id=character.project_id,
                       meta={"prompt": prompt, "character_id": character.id,
                             "mode": gw.mode, "ms": int((time.time() - t0) * 1000)})
    character.ref_image_asset_id = asset.id
    character.video_asset_ref = ""
    return {"asset_id": asset.id, "url": signed_asset_url(asset.id)}


def preview_character_voice(session, text: str, voice: str, emotion: str = "",
                            user_id: int | None = None) -> bytes:
    """音色试听：与正式配音同一用户计费网关，文本限制避免滥用。"""
    return get_gateway_for_payload(session, {"uid": user_id}).tts(
        (text or "这是该角色的音色试听。")[:500], voice or None, emotion)


def gen_bgm_for_episode(session, payload: dict) -> dict:
    """BGM 为明确的本地合成能力，不计主站模型费用。"""
    episode = session.get(Episode, payload["episode_id"])
    if not episode:
        raise ValueError("剧集不存在")
    style = (payload.get("style") or "悬疑").strip() or "悬疑"
    total = sum(max(1.0, float(s.duration_sec or 4))
                for s in session.query(Shot).filter_by(episode_id=episode.id).all()
                if s.enabled)
    gw = local_bgm_gateway()
    t0 = time.time()
    data = gw.gen_bgm(style, max(15.0, total))
    asset = save_asset(session, kind="audio", data=data, ext=_audio_ext(data),
                       episode_id=episode.id,
                       meta={"bgm": True, "style": style, "mode": "local",
                             "ms": int((time.time() - t0) * 1000)})
    return {"asset_id": asset.id, "url": signed_asset_url(asset.id), "style": style}


def asset_for_project(session, source: Asset, project_id: int,
                      episode_id: int | None = None) -> Asset:
    """个人原件在项目内生成轻量副本；共享文件路径，删除时按路径引用计数清理。"""
    if source.project_id == project_id:
        return source
    if source.project_id is not None or source.episode_id is not None or source.shot_id is not None:
        raise ValueError("只能把个人独立素材加入项目")
    meta = dict(source.meta or {})
    meta.update({"standalone": False, "library_copy": True,
                 "source_asset_id": source.id})
    asset = Asset(kind=source.kind, path=source.path, mime=source.mime,
                  project_id=project_id, episode_id=episode_id,
                  user_id=source.user_id, meta=meta)
    session.add(asset)
    session.flush()
    return asset


def asset_for_series(session, source: Asset, project_id: int, user_id: int) -> Asset:
    """已授权项目素材导入为另一项目的同路径轻量副本；权限由调用方复核。"""
    if source.project_id == project_id:
        return source
    existing = (session.query(Asset).filter_by(project_id=project_id, path=source.path,
                                               kind=source.kind).first())
    if existing:
        return existing
    meta = dict(source.meta or {})
    meta.update({"series_copy": True, "source_asset_id": source.id})
    asset = Asset(kind=source.kind, path=source.path, mime=source.mime,
                  project_id=project_id, user_id=user_id, meta=meta)
    session.add(asset)
    session.flush()
    return asset


def gen_standalone_asset(session, payload: dict) -> dict:
    """素材库独立生图/视频/配音，复用用户三档网关，不依赖项目或镜头。"""
    kind = payload.get("kind")
    uid = payload.get("uid")
    if kind not in ("image", "video", "audio") or not uid:
        raise ValueError("独立素材任务参数不完整")
    gw = get_gateway_for_payload(session, payload)
    t0 = time.time()
    if kind == "audio":
        text = (payload.get("text") or "").strip()
        if not text:
            raise ValueError("请输入配音文本")
        voice = (payload.get("voice") or "").strip()
        emotion = (payload.get("emotion") or "").strip()
        data = gw.tts(text, voice or None, emotion)
        asset = save_asset(session, kind="audio", data=data, ext=_audio_ext(data),
                           user_id=uid,
                           meta={"standalone": True, "text": text, "voice": voice,
                                 "emotion": emotion, "mode": gw.mode,
                                 "ms": int((time.time() - t0) * 1000)})
        return {"asset_id": asset.id, "url": signed_asset_url(asset.id), "kind": kind}

    prompt = (payload.get("prompt") or "").strip()
    if not prompt:
        raise ValueError("请输入画面或视频提示词")
    from . import moderation
    hits = moderation.moderate(session, payload, prompt, f"独立素材 {kind} prompt")
    if kind == "image":
        data = gw.gen_image(prompt, load_config().get("image", {}).get("size"))
        meta = {"standalone": True, "prompt": prompt, "mode": gw.mode,
                "ms": int((time.time() - t0) * 1000)}
        if hits:
            meta["moderation"] = hits
        asset = save_asset(session, kind="image", data=data, ext=".png",
                           user_id=uid, meta=meta)
        return {"asset_id": asset.id, "url": signed_asset_url(asset.id), "kind": kind}

    source = session.get(Asset, payload.get("source_asset_id") or 0)
    if source and source.kind != "image":
        raise ValueError("图生视频参考素材必须是图片")
    if payload.get("source_asset_id") and not source:
        raise ValueError("图生视频参考素材不存在")
    if source:
        from ..models import User
        from ..routers.deps import accessible_project_ids
        owner = session.get(User, uid)
        allowed = (source.project_id in accessible_project_ids(session, owner)
                   if source.project_id and owner else source.user_id == uid)
        if not allowed:
            raise ValueError("无权使用参考素材")
    image = _read_asset_bytes(session, source.id) if source else None
    image_url = None
    pub = (load_config().get("video", {}).get("public_base_url") or "").rstrip("/")
    if source and image is not None and pub:
        exp = int(time.time()) + 2 * 3600
        image_url = (f"{pub}/api/assets/{source.id}/public"
                     f"?expires={exp}&sig={sign_asset(source.id, exp)}")
    if source and gw.mode == "live" and not image_url:
        raise ValueError("图生视频需要可访问的素材文件和公网部署地址，请重新选择图片或改用文生视频")
    ratio = payload.get("ratio") if payload.get("ratio") in ("16:9", "9:16", "1:1") else "16:9"
    requested = float(payload.get("duration_sec") or 5)
    seconds = live_video_duration(requested) if gw.mode == "live" else requested
    data = gw.gen_video(image, prompt, seconds, camera="固定",
                        image_url=image_url, ratio=ratio)
    meta = {"standalone": True, "prompt": prompt, "mode": gw.mode,
            "v_mode": "i2v" if source else "t2v", "ratio": ratio,
            "source_asset_id": source.id if source else None,
            "requested_duration_sec": requested, "duration_sec": seconds,
            "ms": int((time.time() - t0) * 1000)}
    if hits:
        meta["moderation"] = hits
    asset = save_asset(session, kind="video", data=data, ext=".mp4",
                       user_id=uid, meta=meta)
    return {"asset_id": asset.id, "url": signed_asset_url(asset.id), "kind": kind}


def optimize_standalone_prompt(session, payload: dict) -> dict:
    """只根据文字和已有提示词优化；不宣称理解上传图片的视觉内容。"""
    kind = payload.get("kind")
    if kind not in ("image", "video"):
        raise ValueError("提示词优化仅支持图片或视频")
    prompt = (payload.get("prompt") or "").strip()
    if not prompt:
        raise ValueError("请先输入画面描述；上传图片本身不会被用于视觉分析")
    target = "视频生成" if kind == "video" else "图片生成"
    raw = get_gateway_for_payload(session, payload).chat([
        {"role": "system", "content": (
            f"你是专业的{target}提示词编辑。[TASK:asset_prompt] 只根据用户提供的文字优化提示词，"
            "不要声称看见或分析任何图片。保留原始主体和意图，不增加用户未提供的具体人物、品牌或情节。"
            "用用户原文所用语言输出一段可直接提交的提示词，不要解释、引号、标题或代码块。"
            "视频提示词补充自然动作、镜头运动、光线和节奏；图片提示词补充构图、主体、场景、光线和风格。")},
        {"role": "user", "content": prompt},
    ])
    draft = (raw or "").strip()
    if not draft:
        raise ValueError("模型返回了空提示词，请重试")
    return {"draft": draft[:20000]}
