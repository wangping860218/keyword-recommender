"""
fetch_jiancai_v4.py - 建材/检测仪器行业文章搜集脚本 V4
定向行业报告网站 + 新闻源直接采集
"""

import os
import re
import json
import time
import requests
from bs4 import BeautifulSoup
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date
import trafilatura
import readability

OUTPUT_DIR = r"C:\Users\Admin\Desktop\关键词在线内容搜索\水泥稠度凝结测定仪"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept-Language": "zh-CN,zh;q=0.9",
}
TIMEOUT = 20
MAX_WORKERS = 6
MIN_BODY_LEN = 300

# ── 直接订阅的行业报告/数据源URL ──
DIRECT_SOURCES = [
    # 中研网行业报告
    ("https://www.chinairn.com/hyzx/", "中研网-行业研究"),
    ("https://www.chinairn.com/scfx/", "中研网-市场分析"),
    ("https://www.chinairn.com/hyzx/list_9_1.html", "中研网-建材行业"),
    # 中国报告大厅
    ("https://www.chinabgao.com/hangye/jiancai/", "中国报告大厅-建材"),
    ("https://www.chinabgao.com/hangye/yiqiyibiao/", "中国报告大厅-仪器仪表"),
    # 前瞻产业研究院
    ("https://www.qianzhan.com/industryresearch/", "前瞻产业研究院"),
    ("https://www.qianzhan.com/analyst/", "前瞻-分析师专栏"),
    # 中国产业信息网
    ("https://www.cyjj.gov.cn/", "中国产业经济信息网"),
    # 中商情报网
    ("https://www.askci.com/news/", "中商情报网"),
    ("https://www.askci.com/industry/", "中商情报网-行业数据"),
    # 产业信息港
    ("https://www.chanyejj.com/", "产业信息港"),
    # 生意社
    ("https://www.100ppi.com/", "生意社"),
    # 维库仪器仪表网
    ("https://www.veago.com/", "维库仪器仪表"),
    # 中国仪表网
    ("https://www.yiqiwu.com/", "中国仪表网"),
    # 仪众国际
    ("https://www.yitoo.com/", "仪众国际"),
    # 谷易风
    ("https://www.gooio.net/", "谷易风"),
    # 第一报告
    ("https://www.diy report.com/", "第一报告"),
]

# ── 搜索关键词 ──
SEARCH_QUERIES = [
    "建材检测仪器 市场规模 2025",
    "建筑材料检测 市场分析 报告",
    "水泥检测设备 行业数据",
    "试验检测仪器 市场报告",
    "仪器仪表 市场规模 分析 2024 2025",
    "科学仪器 行业研究 数据",
    "第三方检测 市场分析 规模",
    "建材行业 检测设备 市场规模",
    "混凝土检测 仪器 市场",
    "建筑工程检测 市场报告",
    "建筑材料测试 行业数据",
    "质检仪器 市场分析",
    "建筑检测行业 市场规模",
    "材料测试仪器 市场报告",
    "实验室仪器 市场数据",
    "检验检测行业 市场规模 2024 2025",
    "仪器仪表行业 研究报告",
    "建材检测行业 深度分析",
]

INDUSTRY_KEYWORDS = [
    "检测仪", "检测器", "检测设备", "检测仪器", "检验仪", "试验仪",
    "市场规模", "市场分析", "行业报告", "行业数据", "市场数据",
    "仪器", "仪表", "设备", "建材", "水泥", "建筑材料", "实验室",
    "行业现状", "竞争格局", "龙头企业", "出货量", "渗透率", "增长率",
    "市场报告", "行业研究", "第三方检测", "科学仪器", "分析报告",
    "混凝土", "质检", "工程检测", "建材机械", "建筑检测",
    "试验机", "检测行业", "行业规模", "市场份额", "亿元", "万元",
]


def safe_filename(title: str) -> str:
    name = re.sub(r'[\\/:*?"<>|]', '_', title)
    name = re.sub(r'\s+', '_', name)
    return name[:80].strip() or "untitled"


def _fetch_html(url: str) -> tuple[str | None, str | None]:
    try:
        resp = requests.get(url, headers=HEADERS, timeout=TIMEOUT)
        resp.encoding = resp.apparent_encoding or "utf-8"
        if resp.status_code == 200:
            return resp.text, None
        return None, f"HTTP {resp.status_code}"
    except Exception as e:
        return None, str(e)


def collect_from_source(source_url: str, source_name: str, max_articles: int = 15) -> list[dict]:
    """从指定数据源采集文章"""
    results = []
    try:
        html, err = _fetch_html(source_url)
        if not html:
            return results

        soup = BeautifulSoup(html, "lxml")
        seen = set()

        # 提取文章链接
        for a in soup.find_all("a", href=True):
            href = a.get("href", "")
            title = a.get_text(strip=True)

            if not title or len(title) < 8:
                continue

            # 处理相对URL
            if not href.startswith("http"):
                if href.startswith("/"):
                    from urllib.parse import urljoin
                    href = urljoin(source_url, href)
                else:
                    continue

            if href in seen:
                continue

            # 过滤非文章链接
            skip_patterns = ["javascript:", "#", "login", "register", "about", "contact"]
            if any(p in href.lower() for p in skip_patterns):
                continue

            seen.add(href)
            results.append({
                "title": title,
                "url": href,
                "source": source_name,
            })

            if len(results) >= max_articles:
                break

    except Exception as e:
        print(f"  [{source_name}] 采集失败: {e}")

    return results


def search_bing(query: str, max_results: int = 12) -> list[dict]:
    results = []
    try:
        url = f"https://cn.bing.com/search?q={requests.utils.quote(query)}&first=0&count={max_results}"
        html, err = _fetch_html(url)
        if not html:
            return results

        soup = BeautifulSoup(html, "lxml")
        seen = set()

        for item in soup.select("li.b_algo"):
            try:
                a_tag = item.select_one("h2 a")
                if not a_tag:
                    continue
                href = a_tag.get("href", "")
                title = a_tag.get_text(strip=True)
                if href and title and href.startswith("http") and "bing.com" not in href:
                    if href not in seen:
                        seen.add(href)
                        results.append({"title": title, "url": href, "source": "Bing"})
            except:
                continue

    except:
        pass
    return results[:max_results]


def _extract_body(html: str, url: str) -> str:
    try:
        downloaded = trafilatura.fetch_url(url)
        if downloaded:
            text = trafilatura.extract(downloaded, include_comments=False, include_tables=False, output_format="txt")
            if text and len(text.strip()) > MIN_BODY_LEN:
                return text.strip()

        text = trafilatura.extract(html, include_comments=False, include_tables=False, output_format="txt")
        if text and len(text.strip()) > MIN_BODY_LEN:
            return text.strip()

        try:
            doc = readability.Document(html)
            summary = doc.summary()
            if summary:
                soup = BeautifulSoup(summary, "lxml")
                text = soup.get_text(separator="\n", strip=True)
                if len(text) > MIN_BODY_LEN:
                    return text
        except:
            pass

        soup = BeautifulSoup(html, "lxml")
        for tag in soup.find_all(["script", "style", "nav", "header", "footer", "aside"]):
            tag.decompose()
        for sel in ["article", ".article-content", ".article", "#content", ".content",
                     ".post-content", ".main-content", ".news-content", ".detail-content"]:
            el = soup.select_one(sel)
            if el:
                text = el.get_text(separator="\n", strip=True)
                if len(text) > MIN_BODY_LEN:
                    return text
        return ""
    except:
        return ""


def _has_numbers(text: str) -> bool:
    patterns = [
        r'\d+\.?\d*\s*[亿万元]', r'\d+\.?\d*\s*%',
        r'\d+\.?\d*\s*[万吨亿件台个]', r'\d+\.?\d*\s*[增长率|增速|增幅|下降|增长]',
        r'\d{4}\s*[年|季度]', r'\d+\.?\d*\s*[元/万|元/吨]',
    ]
    for p in patterns:
        if re.search(p, text):
            return True
    return False


def _check_title_ratio(text: str) -> float:
    lines = [l.strip() for l in text.split('\n') if l.strip()]
    if not lines:
        return 0
    short_lines = sum(1 for l in lines if len(l) < 15)
    return short_lines / len(lines)


def _is_relevant(title: str, body: str = "") -> bool:
    text = (title + " " + body).lower()
    count = sum(1 for kw in INDUSTRY_KEYWORDS if kw.lower() in text)
    return count >= 1


def process_article(article: dict, idx: int, total: int) -> dict | None:
    url = article.get("url", "")
    title = article.get("title", "")

    if not url or not title or not url.startswith("http"):
        return None

    print(f"  [{idx}/{total}] {title[:40]}...")

    html, err = _fetch_html(url)
    if not html:
        print(f"    失败: {err}")
        return None

    body = _extract_body(html, url)
    if not body or len(body) < MIN_BODY_LEN:
        print(f"    正文过短")
        return None

    if _check_title_ratio(body) >= 0.4:
        print(f"    章节标题过多")
        return None

    if not _has_numbers(body):
        print(f"    无数字数据")
        return None

    if not _is_relevant(title, body):
        print(f"    非相关行业")
        return None

    print(f"    OK ({len(body)}字)")
    return {
        "title": title,
        "url": url,
        "source": article.get("source", "未知"),
        "body": body,
        "saved_at": date.today().isoformat(),
    }


def save_article(article: dict, output_dir: str) -> str:
    title = article["title"]
    filename = safe_filename(title) + ".md"
    filepath = os.path.join(output_dir, filename)

    if os.path.exists(filepath):
        filename = f"{safe_filename(title)}_{int(time.time())}.md"
        filepath = os.path.join(output_dir, filename)

    content = f"""---
title: {title}
url: {article['url']}
source: {article['source']}
saved_at: {article['saved_at']}
---

# {title}

{article['body']}
"""

    with open(filepath, "w", encoding="utf-8") as f:
        f.write(content)

    return filepath


def main():
    print("=" * 60)
    print("建材/检测仪器行业文章搜集 V4")
    print("=" * 60)

    os.makedirs(OUTPUT_DIR, exist_ok=True)
    print(f"输出目录: {OUTPUT_DIR}\n")

    all_articles = []
    seen_urls = set()

    # 第一阶段：直接采集行业数据源
    print("【第一阶段】直接采集行业数据源\n")
    for i, (url, name) in enumerate(DIRECT_SOURCES, 1):
        print(f"[{i}/{len(DIRECT_SOURCES)}] {name}: {url[:50]}...")
        items = collect_from_source(url, name, max_articles=20)
        new_items = [it for it in items if it["url"] not in seen_urls]
        for it in new_items:
            seen_urls.add(it["url"])
        all_articles.extend(new_items)
        print(f"  获取 {len(items)} 条, 新增 {len(new_items)} 条")
        time.sleep(0.5)

    # 第二阶段：Bing搜索补充
    print("\n【第二阶段】Bing搜索补充\n")
    for i, query in enumerate(SEARCH_QUERIES, 1):
        print(f"[{i}/{len(SEARCH_QUERIES)}] {query}")
        items = search_bing(query, max_results=10)
        new_items = [it for it in items if it["url"] not in seen_urls]
        for it in new_items:
            seen_urls.add(it["url"])
        all_articles.extend(new_items)
        print(f"  获取 {len(items)} 条, 新增 {len(new_items)} 条")
        time.sleep(1)

    # 去重
    unique_articles = []
    unique_urls = set()
    for art in all_articles:
        if art["url"] not in unique_urls:
            unique_urls.add(art["url"])
            unique_articles.append(art)

    print(f"\n共 {len(unique_articles)} 篇唯一文章\n")

    print("【第三阶段】提取正文\n")
    valid_articles = []

    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
        futures = {
            executor.submit(process_article, art, i, len(unique_articles)): i
            for i, art in enumerate(unique_articles)
        }

        for future in as_completed(futures):
            try:
                result = future.result()
                if result:
                    valid_articles.append(result)
            except Exception as e:
                print(f"  异常: {e}")

    print(f"\n有效: {len(valid_articles)} 篇\n")

    print("【第四阶段】保存\n")
    saved = 0
    for art in valid_articles:
        try:
            fp = save_article(art, OUTPUT_DIR)
            print(f"  [保存] {os.path.basename(fp)}")
            saved += 1
        except Exception as e:
            print(f"  [失败] {e}")

    print(f"\n{'=' * 60}")
    print(f"完成! 保存 {saved} 篇")
    print("=" * 60)

    summary_file = os.path.join(OUTPUT_DIR, "_summary.json")
    with open(summary_file, "w", encoding="utf-8") as f:
        json.dump({
            "total": len(unique_articles),
            "valid": len(valid_articles),
            "saved": saved,
            "articles": [{"title": a["title"], "url": a["url"], "source": a["source"]} for a in valid_articles]
        }, f, ensure_ascii=False, indent=2)


if __name__ == "__main__":
    main()