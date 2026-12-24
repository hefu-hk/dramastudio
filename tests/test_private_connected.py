"""Private Connected 本地身份、会话撤销、客户网关与交付脚本回归。"""
import json
import os
import sqlite3
import subprocess
import tempfile
import time
from pathlib import Path

os.environ["DRAMASTUDIO_DATA"] = tempfile.mkdtemp(prefix="dramastudio-private-test-")
os.environ["DRAMASTUDIO_TEST_AUTH"] = "1"
os.environ.pop("DRAMASTUDIO_DEPLOYMENT_PROFILE", None)

from fastapi.testclient import TestClient

from backend.app.db import SessionLocal, init_db
from backend.app.gateway import get_gateway_for_payload
from backend.app.gateway.mock import MockGateway
from backend.app.gateway.openai_compat import OpenAICompatGateway
from backend.app.main import app
from backend.app.models import User
from backend.app.security import _signature

client = TestClient(app)
init_db()
ROOT = Path(__file__).parents[1]


def _admin_headers():
    response = client.post("/api/auth/test-session", json={"username": "private-admin", "admin": True})
    return {"Authorization": f"Bearer {response.json()['token']}"}


def test_private_identity_session_revocation_and_customer_gateway(monkeypatch):
    monkeypatch.setenv("DRAMASTUDIO_DEPLOYMENT_PROFILE", "private_connected")
    admin = _admin_headers()
    created = client.post("/api/admin/users/local", headers=admin, json={
        "username": "private-user", "password": "private-pass-123", "display_name": "私有用户",
    })
    assert created.status_code == 200, created.text
    assert "password" not in created.text and "password_hash" not in created.text
    uid = created.json()["id"]
    state = client.get("/api/auth/hefu/enabled")
    assert state.json()["enabled"] is False
    assert state.json()["identity_provider"] == "local_managed"
    assert client.get("/api/auth/hefu/authorize").status_code == 400

    login = client.post("/api/auth/login", json={"username": "private-user", "password": "private-pass-123"})
    assert login.status_code == 200, login.text
    token = login.json()["token"]
    headers = {"Authorization": f"Bearer {token}"}
    assert client.get("/api/projects", headers=headers).status_code == 200
    runtime = client.get("/api/settings/runtime").json()
    assert runtime["deployment_profile"] == "private_connected"
    assert runtime["gateway_provider"] == "mock"
    assert runtime["model_egress"]["telemetry"] is False

    revoked = client.post(f"/api/admin/users/{uid}/revoke-sessions", headers=admin)
    assert revoked.status_code == 200
    assert client.get("/api/projects", headers=headers).status_code == 401
    second = client.post("/api/auth/login", json={"username": "private-user", "password": "private-pass-123"})
    second_headers = {"Authorization": f"Bearer {second.json()['token']}"}
    assert client.get("/api/projects", headers=second_headers).status_code == 200

    reset = client.post(f"/api/admin/users/{uid}/password", headers=admin,
                        json={"password": "new-private-pass-456"})
    assert reset.status_code == 200
    assert client.get("/api/projects", headers=second_headers).status_code == 401
    assert client.post("/api/auth/login", json={
        "username": "private-user", "password": "private-pass-123"}).status_code == 401
    third = client.post("/api/auth/login", json={"username": "private-user", "password": "new-private-pass-456"})
    third_headers = {"Authorization": f"Bearer {third.json()['token']}"}
    assert client.get("/api/projects", headers=third_headers).status_code == 200

    legacy_exp = int(time.time()) + 3600
    legacy = f"{uid}.{legacy_exp}.{_signature(f'{uid}.{legacy_exp}')}"
    assert client.get("/api/projects", headers={"Authorization": f"Bearer {legacy}"}).status_code == 401

    with SessionLocal() as db:
        user = db.get(User, uid)
        user.hefu_token = {"access_token": "not-used-in-private"}
        db.commit()
        mock = get_gateway_for_payload(db, {"uid": uid, "mode": "mock"})
        live = get_gateway_for_payload(db, {"uid": uid, "mode": "live"})
        assert isinstance(mock, MockGateway)
        assert isinstance(live, OpenAICompatGateway)
    disabled = client.patch(f"/api/admin/users/{uid}", headers=admin, json={"status": "disabled"})
    assert disabled.status_code == 200
    assert client.get("/api/projects", headers=third_headers).status_code == 403


def test_local_managed_endpoints_are_not_available_in_saas(monkeypatch):
    monkeypatch.delenv("DRAMASTUDIO_DEPLOYMENT_PROFILE", raising=False)
    admin = _admin_headers()
    response = client.post("/api/admin/users/local", headers=admin,
                           json={"username": "saas-local", "password": "saas-pass-123"})
    assert response.status_code == 404


def test_private_preflight_sbom_and_backup_restore(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    (data / "assets").mkdir()
    (data / "assets" / "sample.txt").write_text("临时素材", "utf-8")
    # 新安装可能从未保存 config.json；备份/恢复必须提供默认 {}，不得要求先改设置。
    (data / "secret.key").write_bytes(b"x" * 32)
    with sqlite3.connect(data / "app.db") as db:
        db.execute("CREATE TABLE acceptance (id INTEGER PRIMARY KEY, value TEXT)")
        db.execute("INSERT INTO acceptance VALUES (1, 'ok')")

    preflight = subprocess.run(
        ["python3", str(ROOT / "scripts/private_preflight.py"), "--data-dir", str(data), "--skip-network"],
        capture_output=True, text=True, timeout=30)
    assert preflight.returncode == 0, preflight.stdout + preflight.stderr
    report = json.loads(preflight.stdout)
    assert report["profile"] == "private_connected"
    assert report["failures"] == 0
    assert "private-pass" not in preflight.stdout

    sbom_dir = tmp_path / "sbom"
    sbom = subprocess.run(["python3", str(ROOT / "scripts/sbom.py"), str(ROOT / "requirements.txt"), str(sbom_dir)],
                          capture_output=True, text=True, timeout=30)
    assert sbom.returncode == 0, sbom.stderr
    assert json.loads((sbom_dir / "sbom.json").read_text())["bomFormat"] == "CycloneDX"
    assert (sbom_dir / "LICENSES.md").exists()

    backup_dir = tmp_path / "backups"
    env = {**os.environ, "DRAMASTUDIO_DATA": str(data), "DS_BACKUP_DIR": str(backup_dir)}
    backup = subprocess.run(["bash", str(ROOT / "scripts/backup.sh")], env=env,
                            capture_output=True, text=True, timeout=30)
    assert backup.returncode == 0, backup.stdout + backup.stderr
    archives = list(backup_dir.glob("ds-*.tgz"))
    assert len(archives) == 1

    restored = tmp_path / "restored"
    restore_env = {**os.environ, "DRAMASTUDIO_DATA": str(restored), "DS_RESTORE_CONFIRM": "YES"}
    restore = subprocess.run(["bash", str(ROOT / "scripts/restore.sh"), str(archives[0])],
                             env=restore_env, capture_output=True, text=True, timeout=30)
    assert restore.returncode == 0, restore.stdout + restore.stderr
    assert (restored / "assets" / "sample.txt").read_text() == "临时素材"
    assert (restored / "secret.key").read_bytes() == b"x" * 32
    assert json.loads((restored / "config.json").read_text()) == {}
    with sqlite3.connect(restored / "app.db") as db:
        assert db.execute("SELECT value FROM acceptance WHERE id=1").fetchone() == ("ok",)
    assert (restored / "secret.key").stat().st_mode & 0o077 == 0
