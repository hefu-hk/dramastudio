"""上传分块限额、媒体格式校验与 ClamAV 扫描。"""
import asyncio as _asyncio
import logging as _logging
import os as _os
import socket as _socket
import struct as _struct
import time as _time
from collections import defaultdict as _defaultdict

from fastapi import HTTPException, UploadFile

_logger = _logging.getLogger(__name__)


def _clamd_scan(data: bytes) -> str:
    host = (_os.getenv("CLAMD_HOST") or "").strip()
    port = int(_os.getenv("CLAMD_PORT", "3310"))
    timeout = max(5, int(_os.getenv("CLAMD_TIMEOUT_SECONDS", "60")))
    with _socket.create_connection((host, port), timeout=timeout) as connection:
        connection.settimeout(timeout)
        connection.sendall(b"zINSTREAM\x00")
        for offset in range(0, len(data), 1024 * 1024):
            chunk = data[offset : offset + 1024 * 1024]
            connection.sendall(_struct.pack("!I", len(chunk)) + chunk)
        connection.sendall(_struct.pack("!I", 0))
        return connection.recv(4096).decode("utf-8", errors="replace").strip("\x00").strip()


def scan_upload(data: bytes) -> None:
    if data.startswith((b"MZ", b"\x7fELF")):
        raise HTTPException(400, "不允许上传可执行文件")
    host = (_os.getenv("CLAMD_HOST") or "").strip()
    required = _os.getenv("UPLOAD_AV_REQUIRED", "false").lower() in {"1", "true", "yes"}
    if not host:
        if required:
            raise HTTPException(503, "文件安全扫描暂时不可用，请稍后重试")
        return
    try:
        response = _clamd_scan(data)
    except Exception as exc:
        _logger.warning("upload_av_failed: %s", type(exc).__name__)
        if required:
            raise HTTPException(503, "文件安全扫描暂时不可用，请稍后重试") from exc
        return
    if response.endswith("FOUND"):
        _logger.warning("upload_malware_detected")
        raise HTTPException(400, "文件未通过安全扫描，请更换文件后重试")
    if not response.endswith("OK") and required:
        _logger.warning("upload_av_unexpected_response")
        raise HTTPException(503, "文件安全扫描暂时不可用，请稍后重试")


async def read_upload(file: UploadFile, max_bytes: int) -> bytes:
    chunks = []
    size = 0
    while chunk := await file.read(1024 * 1024):
        size += len(chunk)
        if size > max_bytes:
            raise HTTPException(413, "上传文件超过大小限制")
        chunks.append(chunk)
    data = b"".join(chunks)
    if not data:
        raise HTTPException(400, "上传文件为空")
    await _asyncio.to_thread(scan_upload, data)
    return data


def valid_media(data: bytes, ext: str) -> bool:
    if ext == ".png":
        return data.startswith(b"\x89PNG\r\n\x1a\n")
    if ext in (".jpg", ".jpeg"):
        return data.startswith(b"\xff\xd8\xff")
    if ext == ".webp":
        return data[:4] == b"RIFF" and data[8:12] == b"WEBP"
    if ext == ".wav":
        return data[:4] == b"RIFF" and data[8:12] == b"WAVE"
    if ext == ".mp3":
        return data.startswith(b"ID3") or (len(data) > 2 and data[0] == 0xFF and data[1] & 0xE0 == 0xE0)
    if ext == ".mp4":
        return len(data) >= 12 and data[4:8] == b"ftyp"
    if ext == ".webm":
        return data.startswith(b"\x1a\x45\xdf\xa3")
    return False


# ---------------- 上传频率限制（防滥用刷盘：登录用户每分钟最多 20 次上传） ----------------

_UPLOAD_WINDOW = 60          # 秒
_UPLOAD_MAX = 20             # 窗口内次数
_upload_log: dict[int, list[float]] = _defaultdict(list)


def check_upload_rate(user_id: int | None) -> None:
    """超出限速抛 429；未登录（不应发生）直接放行由上层鉴权拦截。"""
    if not user_id:
        return
    now = _time.time()
    hits = [t for t in _upload_log.get(user_id, []) if now - t < _UPLOAD_WINDOW]
    if len(hits) >= _UPLOAD_MAX:
        raise HTTPException(429, f"上传过于频繁，请 {_UPLOAD_WINDOW // 60} 分钟内分批操作")
    hits.append(now)
    _upload_log[user_id] = hits
    if len(_upload_log) > 5000:                     # 防内存增长：清理过期窗口
        for k in list(_upload_log):
            _upload_log[k] = [t for t in _upload_log[k] if now - t < _UPLOAD_WINDOW]
            if not _upload_log[k]:
                _upload_log.pop(k, None)
