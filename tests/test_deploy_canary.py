from pathlib import Path


def test_canary_deploy_guards_and_rollback_paths():
    root = Path(__file__).resolve().parents[1]
    script = (root / "scripts/deploy.sh").read_text()
    override = (root / "docker-compose.canary.yml").read_text()
    for command in ("prepare", "activate", "abort", "rollback"):
        assert f"{command})" in script
    assert "require_no_jobs" in script
    assert "已恢复原配置" in script
    assert "dramastudio:previous" in script
    assert "docker-compose.rollback.yml" in script
    assert "--force-recreate" in script
    assert "wait_healthy" in script
    assert "docker-compose.canary.yml" in script
    assert "-p dramastudio-canary" in script
    assert "container_name: dramastudio-canary" in override
    assert "healthcheck:" in override
    assert "DRAMASTUDIO_CANARY_PORT" in override
    assert script.index("require_no_jobs\n  DRAMASTUDIO_CANARY_PORT") > script.index("${COMPOSE[@]}\" build")


def test_runtime_security_is_consistent_across_deploy_variants():
    root = Path(__file__).resolve().parents[1]
    for name in (
        "docker-compose.yml",
        "docker-compose.canary.yml",
        "docker-compose.rollback.yml",
    ):
        content = (root / name).read_text()
        assert "read_only: true" in content
        assert "cap_drop:" in content
        assert "no-new-privileges:true" in content
        assert "UPLOAD_AV_REQUIRED" in content
        assert "host.docker.internal:host-gateway" in content
        assert '127.0.0.1:${DRAMASTUDIO_' in content
