"""公开站点的 SEO/GEO 文件，按管理员配置的正式域名生成。"""
import html
import json
import os
import re
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse, Response
from sqlalchemy.orm import Session

from ..config import FRONTEND_DIR, load_config, private_connected
from ..site_config import get_site_config
from .content import get_enterprise_content, get_home_content
from .deps import get_db

router = APIRouter(include_in_schema=False)


def _ga4_script(site: str, main: str) -> str:
    if private_connected():
        return ""
    measurement_id = os.getenv("GA4_MEASUREMENT_ID", "").strip()
    ads_id = os.getenv("GOOGLE_ADS_TAG_ID", "").strip()
    if not re.fullmatch(r"G-[A-Za-z0-9]+", measurement_id):
        measurement_id = ""
    if not re.fullmatch(r"AW-[0-9]+", ads_id):
        ads_id = ""
    if urlsplit(site).hostname != "drama.hefu.hk" or not (measurement_id or ads_id):
        return ""
    domains = sorted({urlsplit(site).hostname, urlsplit(main).hostname,
                      "www.hefu.hk", "blog.hefu.hk"} - {None, ""})
    config = {
        "send_page_view": False,
        "allow_google_signals": False,
        "allow_ad_personalization_signals": False,
        "linker": {"domains": domains},
    }
    configs = "\n      ".join(
        f'window.gtag("config", {json.dumps(tag_id)}, {json.dumps(config)});'
        for tag_id in (measurement_id, ads_id) if tag_id)
    loader_id = measurement_id or ads_id
    return f"""<script>
    if (navigator.doNotTrack !== "1") {{
      window.dataLayer = window.dataLayer || [];
      window.gtag = function () {{ window.dataLayer.push(arguments); }};
      window.gtag("js", new Date());
      window.dramaGaMeasurementId = {json.dumps(measurement_id)};
      {configs}
      var loadGaScript = function () {{
        var gaScript = document.createElement("script");
        gaScript.async = true;
        gaScript.src = "https://www.googletagmanager.com/gtag/js?id={loader_id}";
        document.head.appendChild(gaScript);
      }};
      if (document.readyState === "complete") {{
        window.setTimeout(loadGaScript, 0);
      }} else {{
        window.addEventListener("load", loadGaScript, {{ once: true }});
      }}
    }}
  </script>"""


def _alternate_links(site: str, path: str) -> str:
    """HK 站点默认英文、CN 站点默认中文，互标 hreflang 并给出 x-default（仅已知双域名）。"""
    host = (urlsplit(site).hostname or "").lower()
    if host.endswith(".hefuhui.com"):
        zh = f"{site}{path}"
        en = f"https://{host[:-len('.hefuhui.com')]}.hefu.hk{path}"
    elif host.endswith(".hefu.hk"):
        en = f"{site}{path}"
        zh = f"https://{host[:-len('.hefu.hk')]}.hefuhui.com{path}"
    else:
        return ""
    return (f'<link rel="alternate" hreflang="en" href="{en}">\n  '
            f'<link rel="alternate" hreflang="zh" href="{zh}">\n  '
            f'<link rel="alternate" hreflang="x-default" href="{en}">')


def _render(filename: str) -> str:
    site_config = get_site_config(load_config())
    site = site_config["public_base_url"]
    main = site_config["main_site_url"]
    text = (FRONTEND_DIR / filename).read_text("utf-8")
    text = (text.replace("https://drama.hefu.hk", site).replace("https://hefu.hk", main)
            .replace("<!-- GA4_SCRIPT -->", _ga4_script(site, main)))
    if filename.endswith(".html"):
        config_json = json.dumps(site_config, ensure_ascii=False).replace("<", "\\u003c")
        script = f'<script id="drama-site-config">window.DRAMA_SITE_CONFIG = {config_json};</script>'
        text = text.replace("</head>", script + "</head>", 1)
        path = "/" + filename
        alternates = _alternate_links(site, path) if filename in ("home.html", "enterprise.html") else ""
        if alternates:
            text = text.replace("</head>", alternates + "\n  </head>", 1)
    return text


def _apply_home_seo(text: str, content: dict) -> str:
    if content.get("seo_title"):
        text = re.sub(r"<title>[^<]*</title>",
                      f"<title>{html.escape(content['seo_title'])}</title>", text, count=1)
    replacements = {
        "description": content.get("seo_description"),
        "og:title": content.get("seo_social_title") or content.get("seo_title"),
        "og:description": content.get("seo_description"),
        "twitter:title": content.get("seo_social_title") or content.get("seo_title"),
        "twitter:description": content.get("seo_description"),
    }
    for key, value in replacements.items():
        if not value:
            continue
        pattern = rf'(<meta (?:name|property)="{re.escape(key)}" content=")[^"]*(")'
        escaped = html.escape(value, quote=True)
        text = re.sub(pattern, lambda match: match.group(1) + escaped + match.group(2), text, count=1)
    return text


def _replace_meta(text: str, key: str, value: str) -> str:
    pattern = rf'(<meta (?:name|property)="{re.escape(key)}" content=")[^"]*(")'
    escaped = html.escape(value, quote=True)
    return re.sub(pattern, lambda match: match.group(1) + escaped + match.group(2), text, count=1)


def _localize_home(text: str, language: str) -> str:
    if language == "zh":
        return text
    data_match = re.search(
        r'<script type="application/json" id="home-text-data">(.*?)</script>', text, re.S)
    if not data_match:
        raise ValueError("营销页语言词典缺失")
    data = json.loads(data_match.group(1))
    translations = data["text"][language]
    meta = data["meta"][language]
    text = re.sub(r'<html lang="zh-CN"',
                  f'<html lang="{meta["lang"]}" data-home-default="{language}"', text, count=1)
    text = _apply_home_seo(text, {
        "seo_title": meta["title"],
        "seo_social_title": meta["socialTitle"],
        "seo_description": meta["description"],
    })
    for key, value in (("keywords", meta["keywords"]), ("author", "HeFu AI Platform"),
                       ("og:site_name", "DramaStudio"), ("og:locale", meta["locale"])):
        text = _replace_meta(text, key, value)

    body_match = re.search(r"<body>(.*?)</body>", text, re.S)
    body = body_match.group(1)
    parts = re.split(r"(<[^>]+>)", body)
    hidden = 0
    for index, part in enumerate(parts):
        if re.match(r"<(?:script|style)\b", part):
            hidden += 1
            continue
        if re.match(r"</(?:script|style)>", part):
            hidden -= 1
            continue
        if part.startswith("<") or hidden:
            continue
        stripped = part.strip()
        if stripped in translations and translations[stripped]:
            translated = html.escape(translations[stripped], quote=False)
            parts[index] = part.replace(stripped, translated, 1)
    text = text[:body_match.start(1)] + "".join(parts) + text[body_match.end(1):]

    schema_match = re.search(
        r'(<script type="application/ld\+json">)(.*?)(</script>)', text, re.S)
    schema = json.loads(schema_match.group(2))
    application = schema["@graph"][0]
    application.update({
        "name": "DramaStudio",
        "applicationSubCategory": meta["schema"]["category"],
        "operatingSystem": meta["schema"]["operatingSystem"],
        "browserRequirements": meta["schema"]["browserRequirements"],
        "description": meta["schema"]["description"],
        "featureList": meta["schema"]["featureList"],
        "inLanguage": meta["lang"],
    })
    application["publisher"]["name"] = "HeFu AI Platform"
    for item in schema["@graph"][1]["mainEntity"]:
        item["name"] = translations.get(item["name"], item["name"])
        answer = item["acceptedAnswer"]
        answer["text"] = translations.get(answer["text"], answer["text"])
    rendered = json.dumps(schema, ensure_ascii=False, indent=2).replace("<", "\\u003c")
    return text[:schema_match.start(2)] + rendered + text[schema_match.end(2):]


def _marketing_language() -> str:
    site = get_site_config(load_config())["public_base_url"]
    return "en" if urlsplit(site).hostname == "drama.hefu.hk" else "zh"


def _localize_enterprise(text: str, language: str) -> str:
    if language == "zh":
        return text
    data_match = re.search(
        r'<script type="application/json" id="enterprise-text-data">(.*?)</script>', text, re.S)
    if not data_match:
        raise ValueError("企业页语言词典缺失")
    data = json.loads(data_match.group(1))
    translations = data["text"][language]
    meta = data["meta"][language]
    text = re.sub(r'<html lang="zh-CN"',
                  f'<html lang="{meta["lang"]}" data-enterprise-default="{language}"', text, count=1)
    text = _apply_home_seo(text, {
        "seo_title": meta["title"], "seo_social_title": meta["title"],
        "seo_description": meta["description"],
    })
    body_match = re.search(r"<body>(.*?)</body>", text, re.S)
    parts = re.split(r"(<[^>]+>)", body_match.group(1))
    hidden = 0
    for index, part in enumerate(parts):
        if re.match(r"<(?:script|style)\b", part):
            hidden += 1
            continue
        if re.match(r"</(?:script|style)>", part):
            hidden -= 1
            continue
        if part.startswith("<") or hidden:
            continue
        stripped = part.strip()
        if stripped in translations:
            parts[index] = part.replace(
                stripped, html.escape(translations[stripped], quote=False), 1)
    return text[:body_match.start(1)] + "".join(parts) + text[body_match.end(1):]


@router.get("/")
def index(request: Request) -> Response:
    """根路径默认 301 到营销页（noindex 的工作台外壳会阻断收录）；?app=1 显式输出应用外壳，保留深链入口。

    私有化联网部署保持根路径即工作台（无公开营销诉求）。
    """
    if request.query_params.get("app") == "1" or private_connected():
        return HTMLResponse(_render("index.html"))
    return RedirectResponse("/home.html", status_code=301)


@router.get("/index.html")
def index_file() -> HTMLResponse:
    return HTMLResponse(_render("index.html"))


@router.get("/home.html")
def home(db: Session = Depends(get_db)) -> HTMLResponse:
    language = _marketing_language()
    text = _localize_home(_render("home.html"), language)
    return HTMLResponse(_apply_home_seo(text, get_home_content(db, language)))


@router.get("/enterprise.html")
def enterprise(db: Session = Depends(get_db)) -> HTMLResponse:
    language = _marketing_language()
    text = _localize_enterprise(_render("enterprise.html"), language)
    return HTMLResponse(_apply_home_seo(text, get_enterprise_content(db, language)))


@router.get("/robots.txt")
def robots() -> PlainTextResponse:
    return PlainTextResponse(_render("robots.txt"))


@router.get("/sitemap.xml")
def sitemap() -> Response:
    return Response(_render("sitemap.xml"), media_type="application/xml")


@router.get("/llms.txt")
def llms() -> PlainTextResponse:
    return PlainTextResponse(_render("llms.txt"))
