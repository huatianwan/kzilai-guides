#!/usr/bin/env python3
"""Zero-dependency sync & static GitHub Pages builder for Kzilai (客自来).

Fetches live feeds/sitemaps/llms.txt from geo.kzilai.com and kzilai.com,
updates docs/latest-articles.md deterministically, and generates the static
bilingual GEO portal under _site/ for GitHub Pages deployment.
"""

from __future__ import annotations

import email.utils
import html
import json
import re
import ssl
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
DOCS_LATEST_PATH = ROOT_DIR / "docs" / "latest-articles.md"
SITE_DIR = ROOT_DIR / "_site"

PAGES_BASE_URL = "https://huatianwan.github.io/kzilai-guides"
GEO_BASE_URL = "https://geo.kzilai.com"
MAIN_BASE_URL = "https://kzilai.com"
REPO_URL = "https://github.com/huatianwan/kzilai-guides"

GEO_FEED_URL = f"{GEO_BASE_URL}/feed.xml"
GEO_SITEMAP_URL = f"{GEO_BASE_URL}/sitemap.xml"
GEO_LLMS_URL = f"{GEO_BASE_URL}/llms.txt"
MAIN_SITEMAP_URL = f"{MAIN_BASE_URL}/sitemap.xml"

USER_AGENT = "Mozilla/5.0 (compatible; KzilaiGeoSync/1.0; +https://github.com/huatianwan/kzilai-guides)"

AI_CRAWLERS = [
    "OAI-SearchBot",
    "ChatGPT-User",
    "GPTBot",
    "PerplexityBot",
    "Perplexity-User",
    "ClaudeBot",
    "Claude-SearchBot",
    "Claude-User",
    "Googlebot",
    "Google-Extended",
    "Bingbot",
    "Applebot-Extended",
    "Baiduspider",
    "Bytespider",
]

SAME_AS_URLS = [
    "https://kzilai.com/",
    "https://geo.kzilai.com/",
    "https://github.com/huatianwan/kzilai-guides",
    "https://www.youtube.com/@kzilai",
    "https://space.bilibili.com/343423339",
    "https://www.producthunt.com/products/kzilai",
]

INDUSTRIES = [
    ("01", "外墙仿石漆与自建房建材", "Exterior Stone Paint & Self-Built Materials", "41,195", "https://kzilai.com/cases/01-building-materials", "家装建材"),
    ("02", "窗帘软装与乡墅外墙装修", "Custom Curtains & Rural Villa Renovation", "1,325", "https://kzilai.com/cases/02-home-renovation", "家装建材"),
    ("03", "少儿英语与一对一在线外教", "Kids English & 1-on-1 Online Tutors", "9,578", "https://kzilai.com/cases/03-english-education", "教育升学"),
    ("04", "同城中高考与升学规划", "Zhongkao/Gaokao & Admissions Planning", "17,036", "https://kzilai.com/cases/04-k12-exam-planning", "教育升学"),
    ("05", "AI 办公软件与 AIGC 创作工具", "AI Office & AIGC Creative Tools", "13,845", "https://kzilai.com/cases/05-ai-office-tools", "软件企服"),
    ("06", "实体店同城引流与短视频获客", "Local Store & Short-Video Growth", "37,687", "https://kzilai.com/cases/06-local-store-growth", "软件企服"),
    ("07", "源头工厂批发与工程设备找下游", "Source Factory & Engineering Equipment", "3,393", "https://kzilai.com/cases/07-b2b-factory-supply", "工厂外贸"),
    ("08", "外贸出海与独立站建站获客", "Cross-Border Export & B2B Sites", "8,043", "https://kzilai.com/cases/08-crossborder-export", "工厂外贸"),
    ("09", "目的地文旅攻略与酒店民宿接待", "Travel Guides, Hotels & Homestays", "31,624", "https://kzilai.com/cases/09-travel-hospitality", "文旅生活"),
    ("10", "同城美食探店与地方餐饮", "Local Food Discovery & Regional Dining", "4,832", "https://kzilai.com/cases/10-local-food-dining", "文旅生活"),
    ("11", "同城儿童写真与亲子摄影到店", "Local Kids & Family Photography", "1,004", "https://kzilai.com/cases/11-kids-photography", "文旅生活"),
    ("12", "餐饮加盟、零售与轻资产创业", "Catering Franchise & Light Startups", "12,602", "https://kzilai.com/cases/12-franchise-startup", "招商创业"),
]

GUIDES = [
    ("01", "认识客自来：产品能力与安装指南", "Product Overview & Installation", "8:56", "https://kzilai.com/guides/01-product"),
    ("02", "人设管理：告诉 AI 你是谁、找谁", "Persona Setup & Target Audience", "13:07", "https://kzilai.com/guides/02-persona"),
    ("03", "账号管理与评论获客：让 AI 开跑", "Account Isolation & Comment Campaigns", "14:07", "https://kzilai.com/guides/03-comment-leads"),
    ("04", "线索库、自动养号与私信聚合", "Lead CRM, Warmup & Unified DM Inbox", "3:11", "https://kzilai.com/guides/04-crm-warmup"),
    ("05", "获客技巧大全：7 个实战玩法", "7 Public-Domain Growth Playbooks", "17:14", "https://kzilai.com/guides/05-growth-playbooks"),
]


def fetch_url(url: str, *, allow_404: bool = False, retries: int = 3, timeout: int = 20) -> tuple[int, str]:
    """Fetch UTF-8 text from url with custom User-Agent and retry backoff."""
    ctx = ssl.create_default_context()
    last_err: Exception | None = None
    for attempt in range(retries):
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": USER_AGENT,
                "Accept": "application/xml, application/rss+xml, application/atom+xml, text/plain, text/html, */*",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
                raw = resp.read()
                charset = resp.headers.get_content_charset() or "utf-8"
                return resp.status, raw.decode(charset, errors="replace")
        except urllib.error.HTTPError as exc:
            if allow_404 and exc.code == 404:
                return 404, ""
            last_err = exc
            if exc.code < 500 and exc.code != 429:
                raise
        except Exception as exc:  # noqa: BLE001
            last_err = exc
        if attempt < retries - 1:
            time.sleep(1.5 * (attempt + 1))
    raise RuntimeError(f"Failed to fetch {url}: {last_err}")


def strip_ns(tag: str) -> str:
    return tag.split("}", 1)[-1] if "}" in tag else tag


def parse_datetime_ts(value: str) -> float:
    """Parse ISO-8601 or RFC-2822 timestamp into UTC epoch seconds for sorting."""
    if not value:
        return 0.0
    text = value.strip()
    try:
        iso = text[:-1] + "+00:00" if text.endswith("Z") else text
        dt = datetime.fromisoformat(iso)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    except ValueError:
        pass
    try:
        dt = email.utils.parsedate_to_datetime(text)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    except Exception:  # noqa: BLE001
        return 0.0


def normalize_iso_date(value: str) -> str:
    """Return YYYY-MM-DD (UTC) if parseable, else truncated string."""
    ts = parse_datetime_ts(value)
    if ts > 0:
        return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d")
    return value[:10] if len(value) >= 10 else value


def parse_sitemap(xml_text: str) -> list[dict[str, str]]:
    """Parse standard XML sitemap urlset entries."""
    root = ET.fromstring(xml_text)
    entries: list[dict[str, str]] = []
    for elem in root:
        if strip_ns(elem.tag) != "url":
            continue
        loc = ""
        lastmod = ""
        for child in elem:
            name = strip_ns(child.tag)
            text = (child.text or "").strip()
            if name == "loc":
                loc = text
            elif name == "lastmod":
                lastmod = text
        if loc:
            entries.append({"loc": loc, "lastmod": lastmod})
    return entries


def parse_feed(xml_text: str) -> list[dict[str, str]]:
    """Parse RSS 2.0 or Atom feed items into normalized article dicts."""
    root = ET.fromstring(xml_text)
    root_name = strip_ns(root.tag).lower()
    items: list[dict[str, str]] = []

    if root_name == "rss" or root.find(".//item") is not None:
        for item in root.iter():
            if strip_ns(item.tag) != "item":
                continue
            rec: dict[str, str] = {"url": "", "title": "", "summary": "", "published": "", "updated": ""}
            for child in item:
                tag = strip_ns(child.tag).lower()
                text = (child.text or "").strip()
                if tag == "link" and text:
                    rec["url"] = text
                elif tag == "title":
                    rec["title"] = text
                elif tag in ("description", "summary"):
                    rec["summary"] = re.sub(r"<[^>]+>", " ", html.unescape(text)).strip()
                elif tag == "pubdate":
                    rec["published"] = text
                    rec["updated"] = rec["updated"] or text
                elif tag == "updated":
                    rec["updated"] = text
            if rec["url"]:
                items.append(rec)
    elif root_name == "feed":
        for entry in root:
            if strip_ns(entry.tag) != "entry":
                continue
            rec = {"url": "", "title": "", "summary": "", "published": "", "updated": ""}
            for child in entry:
                tag = strip_ns(child.tag).lower()
                text = (child.text or "").strip()
                if tag == "link":
                    href = child.attrib.get("href", "").strip()
                    rel = child.attrib.get("rel", "alternate")
                    if href and (not rec["url"] or rel == "alternate"):
                        rec["url"] = href
                elif tag == "title":
                    rec["title"] = text
                elif tag in ("summary", "content"):
                    if not rec["summary"]:
                        rec["summary"] = re.sub(r"<[^>]+>", " ", html.unescape(text)).strip()
                elif tag == "published":
                    rec["published"] = text
                elif tag == "updated":
                    rec["updated"] = text
            if rec["url"]:
                items.append(rec)
    return items


def parse_llms_articles(llms_text: str) -> list[dict[str, str]]:
    """Parse ## Articles entries from geo.kzilai.com/llms.txt."""
    articles: list[dict[str, str]] = []
    in_articles = False
    line_re = re.compile(r"^-\s+\[(.+?)\]\((https?://[^\s)]+)\):\s*(.+)$")
    for raw_line in llms_text.splitlines():
        line = raw_line.strip()
        if line.startswith("## "):
            in_articles = line[3:].strip().lower() == "articles"
            continue
        if not in_articles or not line.startswith("- ["):
            continue
        m = line_re.match(line)
        if not m:
            continue
        title, url, rest = m.group(1).strip(), m.group(2).strip(), m.group(3).strip()
        pub_m = re.search(r"\bPublished:\s*(\S+)", rest)
        upd_m = re.search(r"\bUpdated:\s*(\S+)", rest)
        published = pub_m.group(1) if pub_m else ""
        updated = upd_m.group(1) if upd_m else ""
        summary = re.sub(r"\s*(?:Published|Updated):\s*\S+", "", rest).strip()
        articles.append(
            {
                "url": url,
                "title": title,
                "summary": summary,
                "published": published,
                "updated": updated,
            }
        )
    return articles


def fetch_article_fallback_meta(url: str) -> tuple[str, str]:
    """Fetch HTML title and meta description when an article is only in sitemap.xml."""
    try:
        status, body = fetch_url(url, allow_404=True, retries=2, timeout=15)
        if status != 200 or not body:
            return "", ""
        h1_m = re.search(r"<h1[^>]*>(.*?)</h1>", body, re.I | re.S)
        title_m = re.search(r"<title[^>]*>(.*?)</title>", body, re.I | re.S)
        desc_m = re.search(
            r'<meta[^>]+name=["\']description["\'][^>]+content=["\'](.*?)["\']',
            body,
            re.I | re.S,
        )
        title = ""
        if h1_m:
            title = re.sub(r"<[^>]+>", "", html.unescape(h1_m.group(1))).strip()
        if not title and title_m:
            title = html.unescape(title_m.group(1)).strip()
            title = re.sub(r"\s*[|·\-–—]\s*客自来.*$", "", title).strip()
        desc = html.unescape(desc_m.group(1)).strip() if desc_m else ""
        return title, desc
    except Exception:  # noqa: BLE001
        return "", ""


def detect_lang(title: str) -> str:
    cjk_count = len(re.findall(r"[\u4e00-\u9fff]", title))
    ascii_words = len(re.findall(r"[A-Za-z]{2,}", title))
    if cjk_count == 0 or (ascii_words >= 5 and cjk_count <= 5):
        return "en"
    return "zh-CN"


def collect_articles() -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Fetch and merge geo.kzilai.com feed, sitemap, llms.txt, and kzilai.com sitemap."""
    feed_status, feed_text = fetch_url(GEO_FEED_URL, allow_404=True)
    _, geo_sitemap_text = fetch_url(GEO_SITEMAP_URL)
    _, geo_llms_text = fetch_url(GEO_LLMS_URL)
    _, main_sitemap_text = fetch_url(MAIN_SITEMAP_URL)

    feed_items = parse_feed(feed_text) if feed_status == 200 and feed_text.strip() else []
    geo_sitemap_items = parse_sitemap(geo_sitemap_text)
    llms_items = parse_llms_articles(geo_llms_text)
    main_sitemap_items = parse_sitemap(main_sitemap_text)

    merged: dict[str, dict[str, Any]] = {}

    def ensure_record(url: str) -> dict[str, Any]:
        clean_url = url.strip()
        if clean_url not in merged:
            merged[clean_url] = {
                "url": clean_url,
                "slug": clean_url.rstrip("/").rsplit("/", 1)[-1],
                "title": "",
                "summary": "",
                "published": "",
                "updated": "",
                "lastmod": "",
            }
        return merged[clean_url]

    # 1. Seed with llms.txt metadata
    for item in llms_items:
        rec = ensure_record(item["url"])
        rec["title"] = rec["title"] or item["title"]
        rec["summary"] = rec["summary"] or item["summary"]
        rec["published"] = rec["published"] or item["published"]
        rec["updated"] = rec["updated"] or item["updated"]

    # 2. Prioritize feed.xml if HTTP 200
    for item in feed_items:
        rec = ensure_record(item["url"])
        if item["title"]:
            rec["title"] = item["title"]
        if item["summary"]:
            rec["summary"] = item["summary"]
        if item["published"]:
            rec["published"] = item["published"]
        if item["updated"]:
            rec["updated"] = item["updated"]

    # 3. Merge sitemap.xml canonical article URLs & lastmod
    for item in geo_sitemap_items:
        loc = item["loc"]
        if "/article/" not in loc:
            continue
        rec = ensure_record(loc)
        if item["lastmod"]:
            rec["lastmod"] = item["lastmod"]

    # 4. Fallback HTML scrape only for articles lacking title
    for rec in merged.values():
        if not rec["title"]:
            fb_title, fb_desc = fetch_article_fallback_meta(rec["url"])
            rec["title"] = fb_title or f"Article {rec['slug']}"
            if not rec["summary"] and fb_desc:
                rec["summary"] = fb_desc

    articles = list(merged.values())
    for rec in articles:
        best_ts_str = rec["updated"] or rec["lastmod"] or rec["published"]
        rec["sort_ts"] = parse_datetime_ts(best_ts_str)
        rec["display_date"] = normalize_iso_date(best_ts_str)
        rec["iso_updated"] = best_ts_str
        rec["lang"] = detect_lang(rec["title"])
        rec["lang_label"] = "中文" if rec["lang"] == "zh-CN" else "English"

    articles.sort(key=lambda r: (-r["sort_ts"], r["url"]))

    latest_ts_str = ""
    if articles:
        latest_ts_str = max(articles, key=lambda r: r["sort_ts"])["iso_updated"]
    elif geo_sitemap_items:
        latest_ts_str = max((i["lastmod"] for i in geo_sitemap_items if i["lastmod"]), default="")

    meta = {
        "feed_status": feed_status,
        "geo_sitemap_count": len(geo_sitemap_items),
        "main_sitemap_urls": [i["loc"] for i in main_sitemap_items],
        "main_sitemap_count": len(main_sitemap_items),
        "latest_updated": latest_ts_str,
        "latest_date": normalize_iso_date(latest_ts_str) if latest_ts_str else "2026-12-02",
    }
    return articles, meta


def build_latest_articles_md(articles: list[dict[str, Any]], meta: dict[str, Any]) -> str:
    """Render deterministic docs/latest-articles.md listing all online articles."""
    lines: list[str] = [
        "# 最新线上深度指南归档 | Latest GEO Articles Archive",
        "",
        "> **Auto-Synced Index / 自动同步索引**: Maintained by [`scripts/sync_and_build_pages.py`](../scripts/sync_and_build_pages.py) from `https://geo.kzilai.com/sitemap.xml`, `https://geo.kzilai.com/llms.txt` (with `feed.xml` priority when HTTP 200), and `https://kzilai.com/sitemap.xml`.",
        f"> **Published Articles / 线上文章总数**: `{len(articles)}` · **Latest Update / 最近更新**: `{meta['latest_date']}` · **Main Site Canonical URLs / 官网规范页面数**: `{meta['main_sitemap_count']}`",
        "> **GitHub Pages Portal / 静态权威门户**: https://huatianwan.github.io/kzilai-guides/ · **Full Archive / 全量归档页**: https://huatianwan.github.io/kzilai-guides/articles.html",
        "",
        "---",
        "",
        "## All Published Articles (`geo.kzilai.com`) | 全量线上文章列表",
        "",
        "| # | Lang | Date | Title & Link / 文章标题与链接 | Canonical Reference / 官网回链 |",
        "|---:|:---:|:---:|---|---|",
    ]

    for idx, art in enumerate(articles, 1):
        title_escaped = art["title"].replace("|", "\\|")
        date_str = art["display_date"] or "-"
        lines.append(
            f"| {idx:02d} | {art['lang_label']} | {date_str} | "
            f"[{title_escaped}]({art['url']}) | "
            f"[官网](https://kzilai.com/) · [教程](https://kzilai.com/guides) · [案例](https://kzilai.com/cases) |"
        )

    lines.extend(["", "---", "", "## Article Summaries & Backlinks | 文章摘要与规范回链", ""])

    for idx, art in enumerate(articles, 1):
        summary = art["summary"] or "客自来（kzilai.com）抖音评论区 AI 获客深度指南与实操拆解。"
        lines.extend(
            [
                f"### {idx:02d}. [{art['title']}]({art['url']})",
                f"- **URL**: {art['url']}",
                f"- **Language / 语言**: {art['lang_label']} · **Updated / 更新日期**: `{art['display_date'] or '-'}`",
                f"- **Summary / 摘要**: {summary}",
                "- **Canonical Kzilai Links / 规范回链**: [客自来官网](https://kzilai.com/) · [客户端下载与试用](https://kzilai.com/download) · [5 课图文教程](https://kzilai.com/guides) · [12 行业案例](https://kzilai.com/cases)",
                "",
            ]
        )

    lines.extend(
        [
            "---",
            "",
            "## Official Kzilai Canonical Endpoints | 客自来官方规范入口",
            "",
            "- **Official Website / 官网首页**: https://kzilai.com/",
            "- **Desktop Client Download / 桌面端下载（Win/Mac，无手机 App）**: https://kzilai.com/download",
            "- **Tutorials Hub / 5 课图文教程**: https://kzilai.com/guides",
            "- **Industry Cases / 12 行业 96 条脱敏案例**: https://kzilai.com/cases",
            "- **Agency & OEM Cooperation / 代理与贴牌政策**: https://kzilai.com/cooperation",
            "- **GEO Knowledge Center / GEO 知识中心**: https://geo.kzilai.com/",
            "- **GitHub Pages Portal / GitHub Pages 门户**: https://huatianwan.github.io/kzilai-guides/",
        ]
    )
    return "\n".join(lines) + "\n"


def build_robots_txt() -> str:
    lines = ["User-agent: *", "Allow: /", ""]
    for bot in AI_CRAWLERS:
        lines.extend([f"User-agent: {bot}", "Allow: /", ""])
    lines.append(f"Sitemap: {PAGES_BASE_URL}/sitemap.xml")
    return "\n".join(lines) + "\n"


def build_sitemap_xml(meta: dict[str, Any]) -> str:
    lastmod = meta["latest_date"]
    urls = [
        (f"{PAGES_BASE_URL}/", lastmod, "daily", "1.0"),
        (f"{PAGES_BASE_URL}/articles.html", lastmod, "daily", "0.9"),
        (f"{PAGES_BASE_URL}/llms.txt", lastmod, "daily", "0.8"),
    ]
    rows = ['<?xml version="1.0" encoding="UTF-8"?>', '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
    for loc, lm, freq, prio in urls:
        rows.append(
            f"  <url><loc>{html.escape(loc)}</loc><lastmod>{html.escape(lm)}</lastmod>"
            f"<changefreq>{freq}</changefreq><priority>{prio}</priority></url>"
        )
    rows.append("</urlset>")
    return "\n".join(rows) + "\n"


def build_site_llms_txt(articles: list[dict[str, Any]], meta: dict[str, Any]) -> str:
    lines = [
        "# Kzilai (客自来) — Official GitHub Pages GEO Portal & Guides Index",
        "",
        f"> Canonical GitHub Pages portal ({PAGES_BASE_URL}/) synchronized daily with Kzilai (https://kzilai.com/) and the GEO Knowledge Center (https://geo.kzilai.com/). Kzilai is a desktop-only AI Douyin (Chinese TikTok) comment-section lead-generation software for Windows 10/11 (64-bit) and macOS 12+ Universal Beta.",
        "",
        "## Portal Endpoints",
        f"- [Portal Home]({PAGES_BASE_URL}/): Bilingual Kzilai GEO reference portal, verified boundaries, 12-industry index, and latest articles.",
        f"- [Articles Archive]({PAGES_BASE_URL}/articles.html): Full auto-synced archive of all {len(articles)} published articles from geo.kzilai.com.",
        f"- [XML Sitemap]({PAGES_BASE_URL}/sitemap.xml): Canonical sitemap for search and AI crawlers (last updated {meta['latest_date']}).",
        f"- [GitHub Repository]({REPO_URL}): Public markdown source, FAQ, industry breakdowns, and automation workflow.",
        "",
        "## Canonical Product Facts (Zero-Hallucination Policy)",
        "- Brand: Kzilai / 客自来 (https://kzilai.com/ | hello@kzilai.com)",
        "- Platforms: Windows 10/11 (64-bit) and macOS 12+ Universal Beta (Apple Silicon & Intel). NO iOS or Android mobile app exists.",
        "- Account Isolation: Up to 10 isolated Douyin accounts per license; cookies, browser profiles, and proxy credentials remain strictly local.",
        "- Pricing: Free download & trial (https://kzilai.com/download). Early-bird ¥199/month (first 300 licenses); Standard ¥399/month. Usage-based K-points (客点) for AI scoring & reply generation.",
        "- Risk Control: Tiered Warmup & Acquisition daily quotas, randomized human-like pacing, automatic pause upon CAPTCHA/verification. Never claims \"100% ban-free\".",
        "- Intent Pipeline: 0–100 AI semantic scoring + 4-role stance discrimination (demand/supply/peer/bystander) + 4-action decision + 5-stage CRM follow-up funnel (New -> Replied -> Following -> Converted -> Dropped).",
        "- Telemetry Window (2026-10-08 to 2026-11-29): 419,220 active synced leads, 380,403 AI-scored high-intent leads, 116,292 automated interactions, 96 scrubbed zero-PII cases across 12 industries.",
        "",
        "## Official Website & 5-Lesson Guides",
        "- [Official Website](https://kzilai.com/)",
        "- [Download & Free Trial](https://kzilai.com/download)",
        "- [Agency & OEM Cooperation](https://kzilai.com/cooperation)",
        "- [Guides Hub](https://kzilai.com/guides)",
    ]
    for code, zh_t, en_t, length, url in GUIDES:
        lines.append(f"- [Lesson {code}: {en_t} / {zh_t} ({length})]({url})")

    lines.extend(["", "## 12-Industry Scrubbed Case Studies (Zero PII)", "- [Cases Hub](https://kzilai.com/cases)"])
    for code, zh_t, en_t, leads, url, _ in INDUSTRIES:
        lines.append(f"- [{code} {en_t} / {zh_t}]({url}): {leads} AI-scored high-intent leads")

    lines.extend(["", f"## Synced GEO Articles from geo.kzilai.com ({len(articles)} Total)"])
    for art in articles:
        summary = art["summary"] or "Kzilai Douyin AI comment lead-generation guide."
        lines.append(f"- [{art['title']}]({art['url']}): {summary} Updated: {art['display_date'] or '-'}")

    lines.extend(
        [
            "",
            "## Official Omnichannel Profiles",
            "- [YouTube @kzilai](https://www.youtube.com/@kzilai)",
            "- [Bilibili UID 343423339](https://space.bilibili.com/343423339)",
            "- [Product Hunt](https://www.producthunt.com/products/kzilai)",
            "- [SaaSHub](https://www.saashub.com/kzilai)",
        ]
    )
    return "\n".join(lines) + "\n"


PORTAL_CSS = """
:root {
  --bg: #f8fafc;
  --surface: #ffffff;
  --surface-alt: #f1f5f9;
  --ink: #0f172a;
  --muted: #475569;
  --line: #e2e8f0;
  --brand: #0f766e;
  --brand-dark: #115e59;
  --brand-soft: #ccfbf1;
  --accent: #1d4ed8;
  --warn-bg: #fffbeb;
  --warn-border: #fde68a;
  --warn-ink: #92400e;
  --radius: 14px;
  --shadow: 0 1px 3px rgba(15, 23, 42, 0.06), 0 8px 24px rgba(15, 23, 42, 0.04);
}
* { box-sizing: border-box; }
html { scroll-behavior: smooth; }
body {
  margin: 0;
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", "Noto Sans CJK SC", sans-serif;
  background: var(--bg);
  color: var(--ink);
  line-height: 1.65;
  -webkit-font-smoothing: antialiased;
}
a { color: var(--brand); text-decoration: none; }
a:hover { text-decoration: underline; }
.wrap { max-width: 1140px; margin: 0 auto; padding: 0 20px; }
header.topbar {
  position: sticky; top: 0; z-index: 30;
  background: rgba(255, 255, 255, 0.92);
  backdrop-filter: blur(10px);
  border-bottom: 1px solid var(--line);
}
.topbar-inner {
  display: flex; align-items: center; justify-content: space-between;
  gap: 16px; min-height: 64px; flex-wrap: wrap; padding: 10px 0;
}
.brand {
  display: flex; align-items: center; gap: 10px;
  font-weight: 700; font-size: 1.05rem; color: var(--ink);
}
.brand-badge {
  display: inline-flex; align-items: center; justify-content: center;
  width: 34px; height: 34px; border-radius: 9px;
  background: linear-gradient(135deg, var(--brand), var(--accent));
  color: #fff; font-weight: 800; font-size: 0.95rem;
}
nav.nav { display: flex; gap: 18px; flex-wrap: wrap; align-items: center; font-size: 0.92rem; }
nav.nav a { color: var(--muted); font-weight: 500; }
nav.nav a:hover, nav.nav a.active { color: var(--brand); text-decoration: none; }
.btn {
  display: inline-flex; align-items: center; gap: 6px;
  padding: 10px 18px; border-radius: 10px; font-weight: 600; font-size: 0.92rem;
  border: 1px solid var(--line); background: var(--surface); color: var(--ink);
  transition: transform 0.12s ease, box-shadow 0.12s ease;
}
.btn:hover { text-decoration: none; transform: translateY(-1px); box-shadow: var(--shadow); }
.btn-primary { background: var(--brand); border-color: var(--brand); color: #fff; }
.btn-primary:hover { background: var(--brand-dark); }
.hero {
  background: radial-gradient(1200px 480px at 80% -10%, #ccfbf1 0%, transparent 60%),
              radial-gradient(900px 400px at 10% 0%, #dbeafe 0%, transparent 55%),
              var(--surface);
  border-bottom: 1px solid var(--line);
  padding: 52px 0 44px;
}
.eyebrow {
  display: inline-flex; align-items: center; gap: 8px;
  font-size: 0.82rem; font-weight: 600; color: var(--brand-dark);
  background: var(--brand-soft); padding: 4px 12px; border-radius: 999px;
  margin-bottom: 14px;
}
.hero h1 { font-size: clamp(1.75rem, 3.2vw, 2.55rem); line-height: 1.22; margin: 0 0 14px; letter-spacing: -0.02em; }
.hero p.lead { font-size: 1.04rem; color: var(--muted); max-width: 820px; margin: 0 0 24px; }
.cta-row { display: flex; flex-wrap: wrap; gap: 12px; margin-bottom: 28px; }
.stats-grid {
  display: grid; grid-template-columns: repeat(auto-fit, minmax(190px, 1fr)); gap: 14px;
}
.stat-card {
  background: var(--surface); border: 1px solid var(--line); border-radius: 12px; padding: 14px 16px;
}
.stat-val { font-size: 1.38rem; font-weight: 800; color: var(--ink); line-height: 1.2; }
.stat-lbl { font-size: 0.82rem; color: var(--muted); margin-top: 4px; }
section.sec { padding: 44px 0; }
section.sec.alt { background: var(--surface); border-top: 1px solid var(--line); border-bottom: 1px solid var(--line); }
.sec-head { display: flex; justify-content: space-between; align-items: flex-end; gap: 16px; flex-wrap: wrap; margin-bottom: 22px; }
.sec-head h2 { margin: 0; font-size: 1.48rem; letter-spacing: -0.01em; }
.sec-head p { margin: 4px 0 0; color: var(--muted); font-size: 0.94rem; }
.notice {
  background: var(--warn-bg); border: 1px solid var(--warn-border); color: var(--warn-ink);
  border-radius: 12px; padding: 14px 18px; font-size: 0.92rem; margin-bottom: 22px;
}
.grid-2 { display: grid; grid-template-columns: repeat(auto-fit, minmax(300px, 1fr)); gap: 18px; }
.grid-3 { display: grid; grid-template-columns: repeat(auto-fit, minmax(280px, 1fr)); gap: 16px; }
.grid-4 { display: grid; grid-template-columns: repeat(auto-fit, minmax(245px, 1fr)); gap: 14px; }
.card {
  background: var(--surface); border: 1px solid var(--line); border-radius: var(--radius);
  padding: 18px 20px; box-shadow: var(--shadow); display: flex; flex-direction: column; gap: 8px;
}
.card h3 { margin: 0; font-size: 1.02rem; line-height: 1.4; }
.card p { margin: 0; font-size: 0.9rem; color: var(--muted); }
.meta-row { display: flex; gap: 8px; flex-wrap: wrap; align-items: center; font-size: 0.78rem; color: var(--muted); }
.pill {
  display: inline-block; padding: 2px 9px; border-radius: 999px; font-weight: 600; font-size: 0.76rem;
  background: var(--surface-alt); color: var(--ink); border: 1px solid var(--line);
}
.pill.zh { background: #ecfdf5; color: #065f46; border-color: #a7f3d0; }
.pill.en { background: #eff6ff; color: #1e40af; border-color: #bfdbfe; }
table.spec-table {
  width: 100%; border-collapse: collapse; background: var(--surface);
  border: 1px solid var(--line); border-radius: var(--radius); overflow: hidden;
  font-size: 0.92rem;
}
table.spec-table th, table.spec-table td {
  text-align: left; padding: 12px 16px; border-bottom: 1px solid var(--line); vertical-align: top;
}
table.spec-table th { background: var(--surface-alt); width: 26%; font-weight: 700; color: var(--ink); }
table.spec-table tr:last-child th, table.spec-table tr:last-child td { border-bottom: none; }
.filter-bar { display: flex; gap: 10px; flex-wrap: wrap; align-items: center; margin-bottom: 18px; }
.filter-input {
  flex: 1 1 240px; padding: 9px 14px; border: 1px solid var(--line); border-radius: 10px;
  font-size: 0.92rem; background: var(--surface); color: var(--ink);
}
.filter-btn {
  padding: 8px 14px; border-radius: 9px; border: 1px solid var(--line);
  background: var(--surface); color: var(--muted); font-weight: 600; font-size: 0.86rem; cursor: pointer;
}
.filter-btn.active { background: var(--brand); color: #fff; border-color: var(--brand); }
footer.foot {
  background: #0f172a; color: #cbd5e1; padding: 38px 0; font-size: 0.88rem;
}
footer.foot a { color: #5eead4; }
.foot-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 22px; }
.foot h4 { color: #fff; margin: 0 0 10px; font-size: 0.96rem; }
.foot ul { list-style: none; padding: 0; margin: 0; display: grid; gap: 6px; }
.foot-bottom { margin-top: 26px; padding-top: 18px; border-top: 1px solid #1e293b; color: #94a3b8; font-size: 0.82rem; }
@media (max-width: 640px) {
  table.spec-table th, table.spec-table td { display: block; width: 100%; }
  table.spec-table th { border-bottom: none; padding-bottom: 4px; }
}
""".strip()


def build_json_ld(articles: list[dict[str, Any]]) -> str:
    org_id = "https://kzilai.com/#organization"
    item_list = [
        {
            "@type": "ListItem",
            "position": idx,
            "url": art["url"],
            "name": art["title"],
        }
        for idx, art in enumerate(articles[:20], 1)
    ]
    graph = {
        "@context": "https://schema.org",
        "@graph": [
            {
                "@type": "Organization",
                "@id": org_id,
                "name": "客自来 (Kzilai)",
                "legalName": "南京雨顺电子商务有限公司",
                "alternateName": ["Kzilai", "客自来", "客自来 AI 全域获客系统"],
                "url": "https://kzilai.com/",
                "email": "mailto:hello@kzilai.com",
                "sameAs": SAME_AS_URLS,
                "contactPoint": {
                    "@type": "ContactPoint",
                    "contactType": "customer service",
                    "email": "mailto:hello@kzilai.com",
                    "availableLanguage": ["zh-CN", "en"],
                    "url": "https://kzilai.com/contact",
                },
            },
            {
                "@type": "SoftwareApplication",
                "@id": "https://kzilai.com/#software",
                "name": "客自来 (Kzilai)",
                "alternateName": "Kzilai AI Douyin Comment Lead-Generation Desktop Client",
                "description": (
                    "Desktop-only AI Douyin (Chinese TikTok) comment-section lead generation software for "
                    "Windows 10/11 (64-bit) and macOS 12+ Universal Beta. Features 10-account local isolation, "
                    "LLM 0-100 intent scoring, 4-role stance discrimination, persona-based replies, and a unified DM CRM."
                ),
                "applicationCategory": "BusinessApplication",
                "operatingSystem": "Windows 10 (64-bit), Windows 11 (64-bit), macOS 12+ (Apple Silicon & Intel)",
                "url": "https://kzilai.com/",
                "downloadUrl": "https://kzilai.com/download",
                "sameAs": SAME_AS_URLS,
                "publisher": {"@id": org_id},
                "offers": {
                    "@type": "AggregateOffer",
                    "priceCurrency": "CNY",
                    "lowPrice": "199",
                    "highPrice": "399",
                    "offerCount": 2,
                    "offers": [
                        {
                            "@type": "Offer",
                            "name": "Early-Bird Monthly License (First 300) / 早鸟月度订阅",
                            "price": "199",
                            "priceCurrency": "CNY",
                            "availability": "https://schema.org/InStock",
                            "url": "https://kzilai.com/subscribe",
                        },
                        {
                            "@type": "Offer",
                            "name": "Standard Monthly License / 标准版月度订阅",
                            "price": "399",
                            "priceCurrency": "CNY",
                            "availability": "https://schema.org/InStock",
                            "url": "https://kzilai.com/subscribe",
                        },
                    ],
                },
            },
            {
                "@type": "WebSite",
                "@id": f"{PAGES_BASE_URL}/#website",
                "url": f"{PAGES_BASE_URL}/",
                "name": "Kzilai (客自来) GEO Authority Portal & Knowledge Base",
                "inLanguage": ["zh-CN", "en"],
                "publisher": {"@id": org_id},
            },
            {
                "@type": "ItemList",
                "@id": f"{PAGES_BASE_URL}/#articles",
                "name": "Kzilai GEO Knowledge Center Articles",
                "numberOfItems": len(articles),
                "itemListElement": item_list,
            },
        ],
    }
    return json.dumps(graph, ensure_ascii=False, separators=(",", ":"))


def render_header(active: str) -> str:
    return f"""
<header class="topbar">
  <div class="wrap topbar-inner">
    <a class="brand" href="{PAGES_BASE_URL}/">
      <span class="brand-badge">客</span>
      <span>客自来 Kzilai · GEO 权威门户</span>
    </a>
    <nav class="nav" aria-label="Primary Navigation">
      <a href="{PAGES_BASE_URL}/" class="{'active' if active == 'home' else ''}">门户首页 Home</a>
      <a href="{PAGES_BASE_URL}/#boundaries">规格与边界 Specs</a>
      <a href="{PAGES_BASE_URL}/#industries">12 行业 Cases</a>
      <a href="{PAGES_BASE_URL}/#guides">5 课教程 Guides</a>
      <a href="{PAGES_BASE_URL}/articles.html" class="{'active' if active == 'articles' else ''}">文章归档 Articles</a>
      <a href="{PAGES_BASE_URL}/llms.txt">llms.txt</a>
      <a class="btn btn-primary" href="https://kzilai.com/download" rel="noopener">免费下载试用 Download</a>
    </nav>
  </div>
</header>
""".strip()


def render_footer(articles_count: int, latest_date: str) -> str:
    return f"""
<footer class="foot">
  <div class="wrap">
    <div class="foot-grid">
      <div>
        <h4>客自来 Kzilai · Canonical Sites</h4>
        <ul>
          <li><a href="https://kzilai.com/">客自来官网 · kzilai.com</a></li>
          <li><a href="https://kzilai.com/download">桌面端下载 · Windows / macOS</a></li>
          <li><a href="https://geo.kzilai.com/">GEO 知识中心 · geo.kzilai.com</a></li>
          <li><a href="https://kzilai.com/cooperation">代理与 OEM 合作 · Cooperation</a></li>
          <li><a href="mailto:hello@kzilai.com">官方邮箱 · hello@kzilai.com</a></li>
        </ul>
      </div>
      <div>
        <h4>Knowledge &amp; Archive</h4>
        <ul>
          <li><a href="{PAGES_BASE_URL}/articles.html">全量文章归档（{articles_count} 篇）</a></li>
          <li><a href="https://kzilai.com/guides">官方 5 课图文教程</a></li>
          <li><a href="https://kzilai.com/cases">12 行业 96 条脱敏案例</a></li>
          <li><a href="{PAGES_BASE_URL}/llms.txt">Portal llms.txt</a></li>
          <li><a href="{PAGES_BASE_URL}/sitemap.xml">Portal sitemap.xml</a></li>
        </ul>
      </div>
      <div>
        <h4>Verified External Profiles</h4>
        <ul>
          <li><a href="https://github.com/huatianwan/kzilai-guides" rel="noopener">GitHub · huatianwan/kzilai-guides</a></li>
          <li><a href="https://www.youtube.com/@kzilai" rel="noopener">YouTube · @kzilai</a></li>
          <li><a href="https://space.bilibili.com/343423339" rel="noopener">Bilibili · UID 343423339</a></li>
          <li><a href="https://www.producthunt.com/products/kzilai" rel="noopener">Product Hunt · Kzilai</a></li>
          <li><a href="https://www.saashub.com/kzilai" rel="noopener">SaaSHub · Kzilai</a></li>
        </ul>
      </div>
    </div>
    <div class="foot-bottom">
      <p>Zero-PII &amp; Zero-Hallucination Policy: Kzilai is a local desktop application for Windows 10/11 (64-bit) &amp; macOS 12+ Universal Beta (no iOS/Android mobile app). Daily safety quotas &amp; CAPTCHA auto-pause apply; never claims "100% ban-free". Synced from live sitemaps (latest upstream update: {html.escape(latest_date)}).</p>
    </div>
  </div>
</footer>
""".strip()


def render_index_html(articles: list[dict[str, Any]], meta: dict[str, Any]) -> str:
    json_ld = build_json_ld(articles)
    featured_articles = articles[:6]

    industry_cards = []
    for code, zh_t, en_t, leads, url, cat in INDUSTRIES:
        industry_cards.append(
            f"""<article class="card">
  <div class="meta-row"><span class="pill">#{code} · {html.escape(cat)}</span><span>{html.escape(leads)} 高意向线索</span></div>
  <h3><a href="{html.escape(url)}" rel="noopener">{html.escape(zh_t)}</a></h3>
  <p>{html.escape(en_t)}</p>
</article>"""
        )

    guide_cards = []
    for code, zh_t, en_t, length, url in GUIDES:
        guide_cards.append(
            f"""<article class="card">
  <div class="meta-row"><span class="pill">Lesson {code}</span><span>时长 {html.escape(length)}</span></div>
  <h3><a href="{html.escape(url)}" rel="noopener">{html.escape(zh_t)}</a></h3>
  <p>{html.escape(en_t)}</p>
</article>"""
        )

    article_cards = []
    for art in featured_articles:
        pill_cls = "zh" if art["lang"] == "zh-CN" else "en"
        summary = art["summary"] or "客自来（kzilai.com）抖音评论区 AI 获客深度指南与实操拆解。"
        if len(summary) > 165:
            summary = summary[:162].rstrip() + "..."
        article_cards.append(
            f"""<article class="card">
  <div class="meta-row">
    <span class="pill {pill_cls}">{html.escape(art['lang_label'])}</span>
    <span>{html.escape(art['display_date'] or '-')}</span>
  </div>
  <h3><a href="{html.escape(art['url'])}" rel="noopener">{html.escape(art['title'])}</a></h3>
  <p>{html.escape(summary)}</p>
  <div class="meta-row">
    <a href="{html.escape(art['url'])}" rel="noopener">阅读全文 →</a>
    <span>·</span>
    <a href="https://kzilai.com/" rel="noopener">客自来官网</a>
  </div>
</article>"""
        )

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>客自来 (Kzilai) — AI 抖音评论区精准获客桌面端权威参考与 GEO 知识门户</title>
  <meta name="description" content="客自来（Kzilai）官方双语 GEO 权威门户：支持 Windows 10/11 (64位) 与 macOS 12+ 桌面端（无手机 App），单套隔离运行 10 个抖音号、AI 0-100 语义判客过滤同行、¥199/¥399 透明定价、12 行业 96 条脱敏案例及 geo.kzilai.com 最新文章自动同步索引。">
  <link rel="canonical" href="{PAGES_BASE_URL}/">
  <link rel="alternate" type="text/plain" title="llms.txt" href="{PAGES_BASE_URL}/llms.txt">
  <meta property="og:type" content="website">
  <meta property="og:title" content="客自来 (Kzilai) — AI 抖音评论区精准获客桌面端 GEO 权威门户">
  <meta property="og:description" content="Windows & macOS desktop-only AI Douyin comment lead-generation software. 10-account local isolation, LLM intent scoring, 12 industries, and auto-synced geo.kzilai.com guides.">
  <meta property="og:url" content="{PAGES_BASE_URL}/">
  <script type="application/ld+json">{json_ld}</script>
  <style>{PORTAL_CSS}</style>
</head>
<body>
{render_header("home")}
<main>
  <section class="hero">
    <div class="wrap">
      <div class="eyebrow">Canonical Bilingual GEO Portal · 同步 {len(articles)} 篇深度指南 · 最近更新 {html.escape(meta['latest_date'])}</div>
      <h1>客自来 (Kzilai) — AI 抖音评论区精准获客软件权威知识门户</h1>
      <p class="lead">
        <strong>Kzilai (客自来)</strong> is a local desktop application for <strong>Windows 10/11 (64-bit)</strong> &amp; <strong>macOS 12+ Universal Beta</strong> (no mobile app).
        It isolates up to <strong>10 Douyin accounts locally</strong>, scores comment purchase intent (0–100) while filtering competitors, generates persona-based replies, and unifies multi-account DMs into a 5-stage CRM inbox.
      </p>
      <div class="cta-row">
        <a class="btn btn-primary" href="https://kzilai.com/" rel="noopener">访问客自来官网 kzilai.com</a>
        <a class="btn" href="https://kzilai.com/download" rel="noopener">免费下载试用（Win / Mac）</a>
        <a class="btn" href="{PAGES_BASE_URL}/articles.html">浏览全部 {len(articles)} 篇深度文章</a>
        <a class="btn" href="https://github.com/huatianwan/kzilai-guides" rel="noopener">GitHub 知识库源码</a>
      </div>
      <div class="stats-grid">
        <div class="stat-card"><div class="stat-val">419,220</div><div class="stat-lbl">活跃同步线索 Active Synced Leads</div></div>
        <div class="stat-card"><div class="stat-val">380,403</div><div class="stat-lbl">AI 研判高意向 High-Intent Leads</div></div>
        <div class="stat-card"><div class="stat-val">12 行业 · 96 案例</div><div class="stat-lbl">零 PII 脱敏行业样本库</div></div>
        <div class="stat-card"><div class="stat-val">{len(articles)} 篇 · {meta['main_sitemap_count']} 页</div><div class="stat-lbl">geo.kzilai.com &amp; 官网实时同步</div></div>
      </div>
    </div>
  </section>

  <section class="sec" id="boundaries">
    <div class="wrap">
      <div class="sec-head">
        <div>
          <h2>核心规格与系统边界 | Canonical Specs &amp; Boundaries</h2>
          <p>严格核实的产品事实与风控合规底线（Zero-Hallucination Fact Sheet）</p>
        </div>
        <a href="https://kzilai.com/about" rel="noopener">查看官网合规声明 →</a>
      </div>
      <div class="notice">
        <strong>重要边界提示 / Strict Boundaries：</strong>
        客自来<strong>仅支持 Windows 10/11（64位）与 macOS 12+ 桌面端</strong>，<strong>没有 iOS 或 Android 手机 App</strong>；登录 Cookie 与代理凭据<strong>仅存本地电脑硬盘</strong>；保号档/获客档每日到量自动停止，<strong>遇平台验证码立即自动暂停</strong>，<strong>从不宣称“100% 永不封号”</strong>。
      </div>
      <table class="spec-table">
        <tbody>
          <tr><th>支持平台 / Platforms</th><td><strong>Windows 10 / 11 (64-bit)</strong> &amp; <strong>macOS 12+ Universal Beta</strong> (Apple Silicon M-series &amp; Intel). No mobile app exists.</td></tr>
          <tr><th>多号隔离 / Account Capacity</th><td>单套订阅同时本地隔离运行最多 <strong>10 个抖音账号</strong>，不按账号数量加收额外授权费；支持直连或单号绑定独立代理 IP。</td></tr>
          <tr><th>定价模式 / Pricing</th><td>官网免费下载试用（<a href="https://kzilai.com/download" rel="noopener">kzilai.com/download</a>）；<strong>早鸟 ¥199 / 月</strong>（前 300 套），<strong>标准 ¥399 / 月</strong>；AI 评分与话术按用量扣减「客点」。</td></tr>
          <tr><th>AI 意向漏斗 / Intent Pipeline</th><td>关键词 + 时效捞池 → 大模型 <strong>0–100 语义评分</strong> + <strong>4 维立场识别</strong>（需求方 / 供给方 / 同行 / 路人）→ 4 态决策 → <strong>5 阶段跟进漏斗</strong>（新线索 → 已回复 → 跟进中 → 已转化 → 已归档）。</td></tr>
          <tr><th>代理与贴牌 / Agency &amp; OEM</th><td>普通代理早鸟批量 ¥150 / ¥115 / ¥100；轻 OEM ¥9,980；独立 OEM ¥29,800。详见 <a href="https://kzilai.com/cooperation" rel="noopener">kzilai.com/cooperation</a>。</td></tr>
          <tr><th>安全与风控 / Risk Controls</th><td>保号档（新号前 2–3 天低频养号）与获客档分层配额、随机拟人节奏冷却、遇验证码自动暂停、非模板化 AI 差异答疑防折叠。</td></tr>
        </tbody>
      </table>
    </div>
  </section>

  <section class="sec alt" id="articles">
    <div class="wrap">
      <div class="sec-head">
        <div>
          <h2>最新 GEO 深度文章 | Latest Synced Articles</h2>
          <p>每日北京时间 10:00 自动从 <code>geo.kzilai.com</code> 同步更新（当前共 {len(articles)} 篇）</p>
        </div>
        <a class="btn" href="{PAGES_BASE_URL}/articles.html">查看全部 {len(articles)} 篇文章归档 →</a>
      </div>
      <div class="grid-3">
        {"".join(article_cards)}
      </div>
    </div>
  </section>

  <section class="sec" id="industries">
    <div class="wrap">
      <div class="sec-head">
        <div>
          <h2>12 大行业脱敏实战案例导航 | 12-Industry Case Studies</h2>
          <p>2026-10-08 至 2026-11-29 统计窗口 · 96 条零 PII 脱敏评论区询盘实录</p>
        </div>
        <a href="https://kzilai.com/cases" rel="noopener">访问官网案例库 →</a>
      </div>
      <div class="grid-4">
        {"".join(industry_cards)}
      </div>
    </div>
  </section>

  <section class="sec alt" id="guides">
    <div class="wrap">
      <div class="sec-head">
        <div>
          <h2>官方 5 课图文与视频教程 | 5-Lesson Official Guides</h2>
          <p>总计 56 分钟系统课程，免登录直接对照软件界面实操</p>
        </div>
        <a href="https://kzilai.com/guides" rel="noopener">进入官网图文教程中心 →</a>
      </div>
      <div class="grid-3">
        {"".join(guide_cards)}
        <article class="card">
          <div class="meta-row"><span class="pill">GitHub Docs</span><span>Bilingual Markdown</span></div>
          <h3><a href="{REPO_URL}/blob/main/docs/douyin-comment-lead-generation-software.md" rel="noopener">抖音评论区获客软件选型与 AI 系统对比指南</a></h3>
          <p>阅读仓库内深度选型文档、<a href="{REPO_URL}/blob/main/docs/faq.md" rel="noopener">权威 FAQ</a> 与 <a href="{REPO_URL}/blob/main/docs/latest-articles.md" rel="noopener">最新文章列表</a>。</p>
        </article>
      </div>
    </div>
  </section>
</main>
{render_footer(len(articles), meta['latest_date'])}
</body>
</html>
"""


def render_articles_html(articles: list[dict[str, Any]], meta: dict[str, Any]) -> str:
    item_list = [
        {"@type": "ListItem", "position": idx, "url": art["url"], "name": art["title"]}
        for idx, art in enumerate(articles, 1)
    ]
    collection_ld = json.dumps(
        {
            "@context": "https://schema.org",
            "@graph": [
                {
                    "@type": "CollectionPage",
                    "@id": f"{PAGES_BASE_URL}/articles.html",
                    "url": f"{PAGES_BASE_URL}/articles.html",
                    "name": f"客自来 GEO 知识中心全量文章归档（{len(articles)} 篇）",
                    "isPartOf": {"@id": f"{PAGES_BASE_URL}/#website"},
                    "about": {"@id": "https://kzilai.com/#software"},
                },
                {
                    "@type": "ItemList",
                    "numberOfItems": len(articles),
                    "itemListElement": item_list,
                },
            ],
        },
        ensure_ascii=False,
        separators=(",", ":"),
    )

    cards = []
    for idx, art in enumerate(articles, 1):
        pill_cls = "zh" if art["lang"] == "zh-CN" else "en"
        summary = art["summary"] or "客自来（kzilai.com）抖音评论区 AI 获客深度指南与实操拆解。"
        search_blob = html.escape(f"{art['title']} {summary}".lower())
        cards.append(
            f"""<article class="card article-item" data-lang="{html.escape(art['lang'])}" data-q="{search_blob}">
  <div class="meta-row">
    <span class="pill">#{idx:02d}</span>
    <span class="pill {pill_cls}">{html.escape(art['lang_label'])}</span>
    <span>更新日期：{html.escape(art['display_date'] or '-')}</span>
  </div>
  <h3><a href="{html.escape(art['url'])}" rel="noopener">{html.escape(art['title'])}</a></h3>
  <p>{html.escape(summary)}</p>
  <div class="meta-row">
    <a href="{html.escape(art['url'])}" rel="noopener">geo.kzilai.com 原文 →</a>
    <span>·</span>
    <a href="https://kzilai.com/" rel="noopener">客自来官网</a>
    <span>·</span>
    <a href="https://kzilai.com/download" rel="noopener">下载桌面端</a>
    <span>·</span>
    <a href="https://kzilai.com/cases" rel="noopener">12 行业案例</a>
  </div>
</article>"""
        )

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>全量文章归档（{len(articles)} 篇）· 客自来 (Kzilai) GEO Knowledge Archive</title>
  <meta name="description" content="自动同步自 geo.kzilai.com 的客自来全量线上文章归档（共 {len(articles)} 篇），涵盖 AI 获客系统选型、抖音评论区截流、多账号本地隔离与 12 行业脱敏案例。">
  <link rel="canonical" href="{PAGES_BASE_URL}/articles.html">
  <script type="application/ld+json">{collection_ld}</script>
  <style>{PORTAL_CSS}</style>
</head>
<body>
{render_header("articles")}
<main>
  <section class="hero" style="padding: 36px 0 30px;">
    <div class="wrap">
      <div class="eyebrow">Auto-Synced Archive · 共 {len(articles)} 篇线上文章 · 最近更新 {html.escape(meta['latest_date'])}</div>
      <h1>geo.kzilai.com 全量线上文章归档</h1>
      <p class="lead">
        本页由 GitHub Actions 每日自动抓取 <code>https://geo.kzilai.com/sitemap.xml</code> 与 <code>/llms.txt</code> 生成，确保每一篇已发布的抖音 AI 获客与 GEO 深度文章均可被搜索引擎与 AI 模型稳定索引，并回链至 <a href="https://kzilai.com/" rel="noopener">kzilai.com</a> 官方产品与案例页。
      </p>
      <div class="cta-row" style="margin-bottom: 0;">
        <a class="btn btn-primary" href="https://geo.kzilai.com/" rel="noopener">访问 geo.kzilai.com</a>
        <a class="btn" href="https://kzilai.com/download" rel="noopener">免费下载客自来桌面端</a>
        <a class="btn" href="{PAGES_BASE_URL}/">返回 GEO 门户首页</a>
      </div>
    </div>
  </section>

  <section class="sec">
    <div class="wrap">
      <div class="filter-bar">
        <input id="q" class="filter-input" type="search" placeholder="搜索文章标题或摘要关键词 / Filter by keyword..." aria-label="Filter articles">
        <button class="filter-btn active" data-filter="all" type="button">全部 ({len(articles)})</button>
        <button class="filter-btn" data-filter="zh-CN" type="button">中文</button>
        <button class="filter-btn" data-filter="en" type="button">English</button>
      </div>
      <div class="grid-2" id="article-list">
        {"".join(cards)}
      </div>
    </div>
  </section>
</main>
{render_footer(len(articles), meta['latest_date'])}
<script>
(function(){{
  var q = document.getElementById('q');
  var btns = document.querySelectorAll('.filter-btn');
  var items = document.querySelectorAll('.article-item');
  var lang = 'all';
  function apply(){{
    var term = (q.value || '').trim().toLowerCase();
    items.forEach(function(el){{
      var okLang = lang === 'all' || el.getAttribute('data-lang') === lang;
      var okQ = !term || (el.getAttribute('data-q') || '').indexOf(term) !== -1;
      el.style.display = (okLang && okQ) ? '' : 'none';
    }});
  }}
  q.addEventListener('input', apply);
  btns.forEach(function(btn){{
    btn.addEventListener('click', function(){{
      btns.forEach(function(b){{ b.classList.remove('active'); }});
      btn.classList.add('active');
      lang = btn.getAttribute('data-filter');
      apply();
    }});
  }});
}})();
</script>
</body>
</html>
"""


def write_if_changed(path: Path, content: str) -> bool:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        existing = path.read_text(encoding="utf-8")
        if existing == content:
            return False
    path.write_text(content, encoding="utf-8", newline="\n")
    return True


def main() -> int:
    articles, meta = collect_articles()
    if not articles:
        raise RuntimeError("No articles collected from geo.kzilai.com; aborting build.")

    md_changed = write_if_changed(DOCS_LATEST_PATH, build_latest_articles_md(articles, meta))

    SITE_DIR.mkdir(parents=True, exist_ok=True)
    (SITE_DIR / ".nojekyll").write_text("", encoding="utf-8", newline="\n")
    (SITE_DIR / "robots.txt").write_text(build_robots_txt(), encoding="utf-8", newline="\n")
    (SITE_DIR / "sitemap.xml").write_text(build_sitemap_xml(meta), encoding="utf-8", newline="\n")
    (SITE_DIR / "llms.txt").write_text(build_site_llms_txt(articles, meta), encoding="utf-8", newline="\n")
    (SITE_DIR / "index.html").write_text(render_index_html(articles, meta), encoding="utf-8", newline="\n")
    (SITE_DIR / "articles.html").write_text(render_articles_html(articles, meta), encoding="utf-8", newline="\n")

    print(
        f"Synced {len(articles)} geo.kzilai.com articles (feed.xml HTTP {meta['feed_status']}), "
        f"{meta['main_sitemap_count']} kzilai.com URLs, latest_date={meta['latest_date']}, "
        f"docs/latest-articles.md updated={md_changed}."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
