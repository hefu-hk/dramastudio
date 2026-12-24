"""公开日检只汇总 Drama 自动化报告，不读取主站或其他子站报告。"""
import importlib.util
from pathlib import Path

import pytest


MODULE_PATH = Path(__file__).parents[1] / "scripts/daily_check.py"
SPEC = importlib.util.spec_from_file_location("daily_check", MODULE_PATH)
daily_check = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(daily_check)


def _report(root: Path, date: str, name: str, counts: str):
    directory = root / date
    directory.mkdir(parents=True, exist_ok=True)
    (directory / name).write_text(
        "# 自动化报告\n\n- **今日问题**：" + counts + "\n", "utf-8")


def test_daily_report_uses_only_latest_drama_report(tmp_path):
    _report(tmp_path, "2026-11-22", "hefu-hk-drama.md", "P0 ×0，P1 ×1，P2 ×0，P3 ×0")
    _report(tmp_path, "2026-11-23", "hefu-hk-drama.md", "P0 ×0，P1 ×0，P2 ×0，P3 ×0")
    _report(tmp_path, "2026-11-23", "hefu-hk-main.md", "P0 ×9，P1 ×9，P2 ×9，P3 ×9")
    _report(tmp_path, "2026-11-23", "hefu-hk-blog.md", "P0 ×9，P1 ×9，P2 ×9，P3 ×9")

    result = daily_check.check_latest_report(tmp_path)

    assert result["checks"] == "passed"
    assert result["date"] == "2026-11-23"
    assert result["report"].endswith("hefu-hk-drama.md")
    assert result["issues"] == {"P0": 0, "P1": 0, "P2": 0, "P3": 0}


def test_daily_report_fails_on_drama_issue_or_invalid_summary(tmp_path):
    _report(tmp_path, "2026-11-23", "hefu-hk-drama.md", "P0 ×0，P1 ×2，P2 ×0，P3 ×1")
    with pytest.raises(AssertionError, match="待处理问题"):
        daily_check.check_latest_report(tmp_path)

    _report(tmp_path, "2026-11-24", "hefu-hk-drama.md", "P0 ×0，P1 ×0")
    with pytest.raises(AssertionError, match="汇总不完整"):
        daily_check.check_latest_report(tmp_path)


def test_daily_report_requires_a_drama_report(tmp_path):
    _report(tmp_path, "2026-11-23", "hefu-hk-main.md", "P0 ×0，P1 ×0，P2 ×0，P3 ×0")
    with pytest.raises(AssertionError, match="未找到 Drama"):
        daily_check.check_latest_report(tmp_path)


def test_oauth_main_origin_matches_each_production_site():
    assert daily_check.expected_main_origin("https://drama.hefuhui.com") == "https://hefuhui.com"
    assert daily_check.expected_main_origin("https://drama.hefu.hk") == "https://hefu.hk"
