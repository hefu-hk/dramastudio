"""合富宝授权用户的模型、钱包与本应用用量只读代理。"""
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import JSONResponse

from ..gateway import GatewayError
from ..gateway.ext import ext_read
from ..models import User
from .deps import get_current_user

router = APIRouter(prefix="/api/hefu", tags=["hefu-account"])


def _read(user: User, path: str, what: str, params: dict | None = None) -> JSONResponse:
    if not user.hefu_token:
        raise HTTPException(403, "请先通过合富宝授权登录")
    try:
        data = ext_read(user, path, what, params=params)
    except GatewayError as e:
        status = e.status_code or 502
        if status == 401:
            status = 403
        raise HTTPException(status_code=status if 400 <= status < 500 else 502,
                            detail=str(e)) from e
    return JSONResponse(data, headers={"Cache-Control": "no-store"})


def _window(days: int, currency: str) -> dict:
    if currency not in ("", "CNY", "USD"):
        raise HTTPException(400, "currency 仅支持 CNY / USD")
    end = datetime.now(timezone.utc)
    start = end - timedelta(days=days)
    params = {
        "start": start.isoformat().replace("+00:00", "Z"),
        "end": end.isoformat().replace("+00:00", "Z"),
    }
    if currency:
        params["currency"] = currency
    return params


@router.get("/models")
def models(user: User = Depends(get_current_user)):
    return _read(user, "/models", "可用模型清单")


@router.get("/balance")
def balance(currency: str = "", user: User = Depends(get_current_user)):
    if currency not in ("", "CNY", "USD"):
        raise HTTPException(400, "currency 仅支持 CNY / USD")
    return _read(user, "/balance", "钱包余额", {"currency": currency} if currency else None)


@router.get("/usage/summary")
def usage_summary(days: int = Query(30, ge=1, le=31), currency: str = "",
                  user: User = Depends(get_current_user)):
    params = {**_window(days, currency), "group_by": "model"}
    return _read(user, "/usage/summary", "用量汇总", params)


@router.get("/usage/records")
def usage_records(days: int = Query(7, ge=1, le=31), currency: str = "",
                  model: str = Query("", max_length=128), tier: str = "",
                  limit: int = Query(50, ge=1, le=100), cursor: str = Query("", max_length=512),
                  user: User = Depends(get_current_user)):
    if tier not in ("", "basic", "standard", "premium", "custom"):
        raise HTTPException(400, "tier 无效")
    params = {**_window(days, currency), "limit": limit}
    if model:
        params["model"] = model
    if tier:
        params["tier"] = tier
    if cursor:
        params["cursor"] = cursor
    return _read(user, "/usage/records", "用量明细", params)
