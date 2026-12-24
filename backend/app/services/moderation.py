"""内容审核钩子（docs/12 P1 合规项）：可配置敏感词扫描。

- 词表来自 config.json `moderation.words`（管理后台在网关设置中维护，默认空表=不拦截，
  由运营按监管要求与平台定位填写）；enabled=false 可整体关闭。
- 命中不阻断生成（避免误杀中断用户创作），而是：任务 result 打 moderation 标、
  生成内容落 AuditLog（action=moderation.hit）供后台审核队列跟进。
"""
from ..config import load_config


def _words() -> list[str]:
    cfg = (load_config().get("moderation") or {})
    if cfg.get("enabled", True) is False:
        return []
    raw = cfg.get("words") or []
    out = []
    for w in raw:
        w = str(w).strip()
        if w:
            out.append(w.lower())
    return out


def scan(text: str) -> list[str]:
    """返回命中的词表条目（小写匹配，原文返回词表项）。无词表/空文本返回 []。"""
    if not text:
        return []
    words = _words()
    if not words:
        return []
    low = text.lower()
    return [w for w in words if w in low]


def flag_result(result: dict, hits: list[str]) -> None:
    """把命中信息合并进任务 result（幂等，多次扫描取并集）。"""
    if not hits:
        return
    mod = dict(result.get("moderation") or {})
    merged = sorted(set((mod.get("hits") or []) + hits))
    mod["hits"] = merged
    mod["review"] = True
    result["moderation"] = mod


def moderate(session, payload: dict, text: str, target: str,
             result: dict | None = None) -> list[str]:
    """扫描并在命中时：可选给任务 result 打标 + 落 AuditLog（后台审核队列的数据源）。

    审计失败不影响主流程。返回命中列表（未命中为 []）。"""
    hits = scan(text)
    if not hits:
        return []
    if result is not None:
        flag_result(result, hits)
    try:
        from ..models import User
        from ..routers.deps import audit
        user = session.get(User, payload.get("uid")) if payload.get("uid") else None
        audit(session, user, "moderation.hit", target[:128],
              f"命中 {len(hits)} 项：{'/'.join(hits[:8])}")
    except Exception:  # noqa: BLE001 审核埋点失败不阻断生成
        pass
    return hits
