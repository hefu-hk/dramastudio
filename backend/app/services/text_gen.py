"""文案工坊（创作客户端文字能力）：10 种创作类型的 AI 生成。
Job 处理器签名 (session, payload) -> dict；chat 走按用户网关（OAuth 用户钱包计费）。"""
import time

from ..models import Episode, Project, Script, TextAsset

# kind -> (system prompt 附加指令, 输出建议长度)
_KINDS: dict[str, tuple[str, str]] = {
    "titles":        ("为短剧生成 10 个爆款标题，一行一个、编号输出，风格：强钩子、悬念、情绪冲击，适配抖音/红果短剧", "10 个标题"),
    "synopsis":      ("撰写该剧的剧情简介（120~200 字），用于平台详情页，突出核心冲突与看点，不剧透结局", "150 字左右"),
    "ad_copy":       ("撰写 3 条短剧投流广告文案（每条 60~90 字），风格：前 3 秒钩子 + 冲突 + 悬念引导点击，分别侧重：逆袭爽感 / 情感共鸣 / 悬疑钩子", "3 条文案"),
    "voiceover":     ("把给定剧情改写为口播/旁白解说稿（小红书/抖音解说风格），口语化、有节奏感，300~500 字", "300~500 字"),
    "character_bio": ("为指定角色撰写小传（300~500 字）：基本信息、性格、外形、成长弧光、经典台词 2 句", "300~500 字"),
    "worldbuilding": ("撰写故事世界观与背景设定（400~600 字）：时代/地点/社会规则/势力关系/核心设定", "400~600 字"),
    "outline":       ("基于大纲输出分集大纲（每集 80~120 字：本集冲突 + 结尾钩子），编号输出", "每集一段"),
    "rewrite":       ("对给定原文进行润色改写：保持情节与人物，提升文笔与节奏，直接输出改写结果", "与原文相当"),
    "continue":      ("顺着给定原文续写（400~800 字），保持人物性格、文风与叙事视角，直接输出续写内容", "400~800 字"),
    "translate":     ("将给定剧本/文案翻译为目标语言：保留台词格式与情绪，人名可音译，直接输出译文", "与原文相当"),
}

_SYSTEM = (
    "你是资深短剧文案策划。[TASK:text] 根据用户指定的创作类型完成任务：\n"
    "1) 直接输出成品，不要解释、不要 Markdown 代码块；\n"
    "2) 若用户指定语言，全文使用该语言；\n"
    "3) 遵守输出长度与格式要求。"
)


def kinds() -> dict:
    return {k: v[0] for k, v in _KINDS.items()}


def generate_text(session, payload: dict) -> dict:
    project = session.get(Project, payload["project_id"])
    if not project:
        raise ValueError("项目不存在")
    kind = (payload.get("kind") or "").strip()
    if kind not in _KINDS:
        raise ValueError(f"不支持的创作类型：{kind}")
    instruction, length_hint = _KINDS[kind]
    user_input = (payload.get("input") or "").strip()
    if kind in ("rewrite", "continue", "voiceover", "translate") and not user_input:
        raise ValueError("该类型需要提供原文/剧情内容")
    language = (payload.get("language") or "zh").strip() or "zh"

    # 上下文：可选关联剧集的最新剧本摘要 + 项目信息
    context = []
    if payload.get("episode_id"):
        ep = session.get(Episode, payload["episode_id"])
        if ep and ep.project_id == project.id:
            sc = (session.query(Script).filter_by(episode_id=ep.id)
                  .order_by(Script.version.desc()).first())
            if sc and sc.content:
                context.append(f"【本集剧本摘录】\n{sc.content[:3000]}")
    meta_in = {"genre": project.genre or "", "style": project.style or ""}
    ctx_line = f"剧名：{project.title}；题材：{meta_in['genre'] or '未设'}；风格：{meta_in['style'] or '未设'}"

    user = (f"创作类型：{kind}\n{ctx_line}\n"
            f"输出语言：{'中文' if language == 'zh' else language}\n"
            f"任务要求：{instruction}（{length_hint}）")
    if user_input:
        user += f"\n【用户提供的内容】\n{user_input[:6000]}"
    for c in context:
        user += f"\n{c}"

    # 联网搜索（ext/search，费用走 OAuth 用户钱包；仅 OAuth 绑定用户可用）
    web_note = ""
    if payload.get("web_search"):
        from ..models import User as _U
        u = session.get(_U, payload.get("uid")) if payload.get("uid") else None
        if u is not None and (u.hefu_token or {}).get("access_token"):
            from ..gateway.ext import ext_search, GatewayError as _GE
            query = f"{user_input[:120]} {project.title}".strip() or project.title
            try:
                results = ext_search(u, query, max_results=5)
                if results:
                    refs = "\n".join(f"[{i+1}] {r['title']} — {r['snippet'][:120]} ({r['url']})"
                                      for i, r in enumerate(results))
                    user += f"\n【联网参考资料（可引用事实与热点，勿照抄）】\n{refs}"
                    web_note = f"联网检索 {len(results)} 条"
                else:
                    web_note = "无结果"
            except _GE as e:
                web_note = f"跳过（{str(e)[:60]}）"

    from ..gateway import extract_script_text, get_gateway_for_payload
    gw = get_gateway_for_payload(session, payload)
    t0 = time.time()
    raw = gw.chat([{"role": "system", "content": _SYSTEM}, {"role": "user", "content": user}])
    content = extract_script_text(raw)
    if len(content) < 10:
        raise ValueError("生成结果过短，请重试")

    title = (content.strip().splitlines()[0] or kind)[:60]
    t = TextAsset(project_id=project.id, episode_id=payload.get("episode_id"),
             kind=kind, title=title.strip(), content=content.strip(),
             language=language,
             meta={"input": user_input[:200], **meta_in, "mode": gw.mode,
                   "web_search": web_note,
                   "ms": int((time.time() - t0) * 1000)},
             user_id=payload.get("uid"))
    session.add(t)
    session.flush()
    result = {"text_id": t.id, "kind": kind, "chars": len(content)}
    from . import moderation
    moderation.moderate(session, payload, content, f"文案 {kind}#{t.id}", result)
    return result
