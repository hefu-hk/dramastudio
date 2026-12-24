#!/usr/bin/env python3
"""双站公开日检与 Drama 报告汇总：不登录、不生成、不扣费，也不发送测试转化事件。"""
import json
import os
import re
import sys
from html.parser import HTMLParser
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


class VisibleText(HTMLParser):
    def __init__(self):
        super().__init__()
        self.hidden = 0
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "head"):
            self.hidden += 1

    def handle_endtag(self, tag):
        if tag in ("script", "style", "head"):
            self.hidden -= 1

    def handle_data(self, data):
        if not self.hidden and data.strip():
            self.parts.append(data.strip())


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


OPENER = build_opener(NoRedirect)


def fetch(base, path):
    request = Request(base + path, headers={"User-Agent": "DramaStudio-Public-Daily-Check/1.0"})
    try:
        response = OPENER.open(request, timeout=20)
    except HTTPError as error:
        if error.code not in (301, 302, 303, 307, 308):
            raise
        response = error
    with response:
        body = response.read().decode("utf-8", "replace")
        return response.status, dict(response.headers), body


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def check_latest_report(directory):
    root = Path(directory)
    reports = sorted(root.glob("20??-??-??/hefu-hk-drama.md"),
                     key=lambda path: path.parent.name, reverse=True)
    require(reports, f"未找到 Drama 自动化报告：{root}")
    report = reports[0]
    text = report.read_text("utf-8")
    summary = re.search(r"^\s*[-*]\s*\*\*今日问题\*\*[：:]\s*(.+)$", text, re.M)
    require(summary, f"报告缺少今日问题汇总：{report}")
    found = {level: int(count) for level, count in
             re.findall(r"P([0-3])\s*[×xX]\s*(\d+)", summary.group(1))}
    require(set(found) == set("0123"), f"报告 P0-P3 汇总不完整：{report}")
    issues = {f"P{level}": found[level] for level in "0123"}
    require(not any(issues.values()), f"Drama 自动化报告存在待处理问题：{issues}")
    return {"report": str(report), "date": report.parent.name,
            "issues": issues, "checks": "passed"}


def expected_main_origin(base):
    return "https://hefu.hk" if urlsplit(base).hostname == "drama.hefu.hk" else "https://hefuhui.com"


def check_site(base):
    is_hk = urlsplit(base).hostname == "drama.hefu.hk"
    status, _, home = fetch(base, "/home.html")
    require(status == 200, "营销页不可访问")
    require('name="robots" content="index,follow' in home, "营销页不可索引")
    require('rel="canonical"' in home and 'name="viewport"' in home, "营销页 canonical/viewport 缺失")
    require('data-oauth-intent="script"' in home and 'data-cta="hero-demo"' in home, "任务型 CTA 缺失")
    require('href="/?app=1"' in home, "营销页工作台入口缺失")
    require('href="/?app=1#/guide"' in home, "流程说明缺失")
    parser = VisibleText()
    parser.feed(home)
    visible = "\n".join(parser.parts)
    if is_hk:
        require('<html lang="en" data-home-default="en">' in home, "HK 原始 HTML 未默认英文")
        for phrase in ("Short-drama preproduction", "Editable Storyboards", "Team Shot Review",
                       "How this example was made", "FAQ"):
            require(phrase in visible, f"英文公开 HTML 正文缺少：{phrase}")
        require("Which teams is DramaStudio for?" in home, "英文 FAQ 结构化数据缺失")
    else:
        require("这个示例怎样完成" in visible, "示例说明缺失")
        for phrase in ("短剧前期制作", "可编辑分镜", "团队", "多语言", "常见问题"):
            require(phrase in visible, f"公开 HTML 正文缺少：{phrase}")

    status, headers, _root = fetch(base, "/")
    require(status == 301 and "home.html" in headers.get("Location", ""),
            "根路径必须 301 到营销页（解除 noindex 收录阻断）")
    require('name="robots" content="noindex' not in _root, "301 响应体不得携带 noindex")
    status, _, workbench = fetch(base, "/?app=1")
    require(status == 200 and 'name="robots" content="noindex' in workbench, "工作台 noindex 回归")
    status, _, robots = fetch(base, "/robots.txt")
    require(status == 200 and "Sitemap:" in robots and "Disallow: /api/" in robots, "robots.txt 异常")
    require("Disallow: /js/" not in robots and "Disallow: /css/" not in robots,
            "robots.txt 不得阻断营销页渲染资源")
    status, _, sitemap = fetch(base, "/sitemap.xml")
    require(status == 200 and sitemap.count("<url>") == 2
            and "/home.html" in sitemap and "/enterprise.html" in sitemap,
            "sitemap 必须只含产品营销页与企业页")
    status, _, enterprise = fetch(base, "/enterprise.html")
    require(status == 200 and 'rel="canonical"' in enterprise, "企业页不可访问")
    require(("Private Connected Pilot" if is_hk else "Private Connected 联网私有化试点") in enterprise,
            "企业页服务端语言或真实能力边界异常")

    status, _, growth = fetch(base, "/js/growth.js")
    require(status == 200, "增长衡量模块不可访问")
    for event in ("drama_cta_click", "drama_oauth_complete", "drama_first_project", "drama_first_reviewable"):
        require(event in growth, f"缺少事件：{event}")
    require("first_api_call" not in growth, "不得重复上报主站 first_api_call")
    require("linker_param" in growth and "utm_campaign" in growth, "UTM/linker 链路缺失")
    status, _, app = fetch(base, "/js/app.js")
    require(status == 200 and "completeOAuth" in growth and "completeOAuth" in app, "OAuth 激活回跳缺失")
    status, _, projects = fetch(base, "/js/views/projects.js")
    require(status == 200 and "shouldShowActivation" in projects and "data-activation-intent" in projects,
            "授权后首日清单缺失")
    status, _, css = fetch(base, "/css/app.css")
    require(status == 200 and "@media (max-width:640px)" in css and ".activation-actions" in css,
            "移动端激活样式缺失")

    status, _, enabled_body = fetch(base, "/api/auth/hefu/enabled")
    require(status == 200, "OAuth 状态接口异常")
    enabled = json.loads(enabled_body)
    expected_main = expected_main_origin(base)
    if enabled.get("enabled"):
        require(enabled.get("console_url") == expected_main, "OAuth 控制台仍使用旧主站域名")
        path = ("/api/auth/hefu/authorize?utm_source=daily_check&utm_medium=ops"
                "&utm_campaign=first_day_activation&return_url=https%3A%2F%2Finvalid.example")
        status, headers, _ = fetch(base, path)
        require(status == 302, "OAuth 授权入口未返回 302")
        target = headers.get("Location") or headers.get("location") or ""
        parts = urlsplit(target)
        query = parse_qs(parts.query)
        require(parts.scheme == "https" and parts.path.endswith("/oauth/authorize"), "OAuth 目标异常")
        require(f"{parts.scheme}://{parts.netloc}" == expected_main, "OAuth 授权页仍使用旧主站域名")
        require(query.get("utm_source") == ["daily_check"], "OAuth 未保留 UTM")
        require("return_url" not in query, "OAuth 透传了非白名单参数")
        require(all(key in query for key in ("client_id", "redirect_uri", "scope", "state")),
                "OAuth 必要参数不完整")

    require(("window.gtag" in home) == is_hk, "GA4 双站加载边界异常")
    return {"site": base, "oauth_enabled": bool(enabled.get("enabled")), "checks": "passed"}


def main():
    default = "https://drama.hefuhui.com,https://drama.hefu.hk"
    bases = [item.strip().rstrip("/") for item in os.getenv("DRAMASTUDIO_DAILY_BASES", default).split(",") if item.strip()]
    results = []
    for base in bases:
        try:
            results.append(check_site(base))
        except Exception as error:
            results.append({"site": base, "checks": "failed", "error": str(error)})
    try:
        report = check_latest_report(os.getenv(
            "DRAMASTUDIO_REPORTS_DIR", "./reports"))
    except Exception as error:
        report = {"checks": "failed", "error": str(error)}
    print(json.dumps({"results": results, "drama_report": report}, ensure_ascii=False))
    failed = report["checks"] == "failed" or any(item["checks"] == "failed" for item in results)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
