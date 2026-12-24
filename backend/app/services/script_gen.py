"""剧本生成（Job 处理器，签名统一为 (session, payload) -> result dict）。"""
from ..gateway import get_gateway_for_payload
from ..models import Episode, Project, Script

_SYSTEM = (
    "你是资深短剧编剧。[TASK:script] 根据用户的创意输出一集完整短剧剧本，要求：\n"
    "1) 纯文本，不要 Markdown 代码块；"
    "若用户指定了语言，剧本全文（含场景标注与台词）必须使用该语言；\n"
    "2) 用【第X场】（英文用 [Scene X]）标注场次，注明 日/夜（Day/Night）、内/外（Int/Ext）与场景名；\n"
    "3) 每场包含括号内动作/画面描述，台词格式为「角色名：台词」（英文「Name: line」）；\n"
    "4) 短剧节奏：强钩子开场、每场推进冲突、结尾留悬念；全集 800~1500 字（英文 500~900 词）。"
)

# 爆款结构模板（docs/12 P1-2）：用户在生成表单选择后注入 system prompt 的结构要求。
# key 为空串 = 默认节奏（_SYSTEM 已含）。新增模板只需在此登记并在前端 i18n 加标签。
STRUCTURES: dict = {
    "": "",
    "hook_fast": "强钩子快节奏：开场 3 秒内抛出核心冲突或悬念；每 15 秒左右一个情绪爆点或冲突升级；"
                 "不做背景铺垫，信息用动作与对话带出；结尾必须留强悬念钩子。",
    "suspense": "悬疑反转：核心悬念贯穿全剧，开场即给出异常细节作伏笔；信息差驱动，角色与观众认知错位；"
                "全集约两次反转，结尾揭开一层真相并留下更大的谜题。",
    "sweet": "甜宠心动：男女主高互动密度，按误会—心动—小和解的节拍循环；台词轻快有梗，"
             "多写肢体与眼神细节；结尾给高糖时刻并留关系进展钩子。",
    "revenge": "逆袭打脸：开场主角被压制（羞辱/背叛），压抑感拉满；中段第一次小爆发立威；"
               "后段身份或实力揭晓、连环打脸，爽点密集；结尾留更大对手的钩子。",
}


def _structure_prompt(structure: str) -> str:
    extra = STRUCTURES.get(structure or "", None)
    if extra is None:
        raise ValueError(f"未知剧本结构 {structure!r}，可选："
                         + " / ".join(k for k in STRUCTURES if k))
    return _SYSTEM + ("\n结构要求（必须遵守）：" + extra if extra else "")


def _chat_script(session, payload: dict, episode: Episode, idea: str,
                 genre: str, style: str, language: str = "",
                 structure: str = "") -> str:
    user = (f"创意：{idea or '自由发挥一个高冲突短剧故事'}\n"
            f"题材：{genre or '都市情感'}\n"
            f"风格：{style or '快节奏、强钩子'}\n"
            f"集数：第{episode.index}集")
    if language.strip():
        user += f"\n语言：{language.strip()}"
    content = get_gateway_for_payload(session, payload).chat(
        [{"role": "system", "content": _structure_prompt(structure)},
         {"role": "user", "content": user}]).strip()
    if not content:
        raise ValueError("模型返回了空剧本，请重试")
    return content


def _save_script(session, episode_id: int, content: str) -> Script:
    last = (session.query(Script).filter_by(episode_id=episode_id)
            .order_by(Script.version.desc()).first())
    script = Script(episode_id=episode_id, version=(last.version + 1) if last else 1,
                    content=content, source="ai")
    session.add(script)
    session.flush()
    return script


def generate_script(session, payload: dict) -> dict:
    episode = session.get(Episode, payload["episode_id"])
    if not episode:
        raise ValueError("剧集不存在")
    content = _chat_script(
        session, payload,
        episode,
        (payload.get("idea") or "").strip(),
        (payload.get("genre") or "").strip(),
        (payload.get("style_hint") or "").strip(),
        (payload.get("language") or "").strip(),
        (payload.get("structure") or "").strip())
    if (payload.get("language") or "").strip():
        episode.language = payload["language"].strip()[:8]
    script = _save_script(session, episode.id, content)
    result = {"script_id": script.id, "version": script.version, "chars": len(content)}
    from . import moderation
    moderation.moderate(session, payload, content,
                        f"剧本 剧集{episode.id} v{script.version}", result)
    return result


def generate_outline_scripts(session, payload: dict) -> dict:
    """大纲 → 批量分集：按大纲一次创建 N 个剧集并为每集生成 AI 剧本（逐集调用 chat）。"""
    project = session.get(Project, payload["project_id"])
    if not project:
        raise ValueError("项目不存在")
    outline = (payload.get("outline") or "").strip()
    if not outline:
        raise ValueError("请先填写剧情大纲")
    try:
        n = int(payload.get("episode_count") or 3)
    except (TypeError, ValueError):
        n = 3
    n = min(20, max(1, n))
    genre = (payload.get("genre") or project.genre or "").strip()
    style = (payload.get("style_hint") or project.style or "").strip()
    structure = (payload.get("structure") or "").strip()

    last = (session.query(Episode).filter_by(project_id=project.id)
            .order_by(Episode.index.desc()).first())
    start = (last.index + 1) if last else 1
    created = []
    all_hits: list[str] = []
    from . import moderation
    for i in range(n):
        ep = Episode(project_id=project.id, index=start + i,
                     title=f"第{start + i}集")
        session.add(ep)
        session.flush()
        content = _chat_script(session, payload, ep,
                               f"（全集大纲，本集为第{start + i}集，承接推进）{outline}",
                               genre, style, structure=structure)
        s = _save_script(session, ep.id, content)
        created.append({"episode_id": ep.id, "script_id": s.id})
        all_hits += moderation.moderate(
            session, payload, content, f"剧本 剧集{ep.id} v{s.version}")
    result = {"count": n, "episodes": created}
    if all_hits:
        moderation.flag_result(result, sorted(set(all_hits)))
    return result
