"""
fetch_jiancai.py - 建材/检测仪器行业文章搜集脚本
批量搜索、提取、保存行业研究报告文章
"""

import os
import re
import json
import time
import sys
import requests
from pathlib import Path
from bs4 import BeautifulSoup
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date
import trafilatura
import readability

# ── 配置 ──
OUTPUT_DIR = r"C:\Users\Admin\Desktop\关键词在线内容搜索\水泥稠度凝结测定仪"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36",
    "Accept-Language": "zh-CN,zh;q=0.9",
}
TIMEOUT = 15
MAX_WORKERS = 8
MIN_BODY_LEN = 200  # 正文最小长度
SKIP_TITLE_RATIO = 0.4  # 章节标题行占比超过此值则跳过

# ── 搜索关键词 ──
SEARCH_QUERIES = [
    "建材检测仪器 市场规模 竞争格局 2025",
    "建筑材料检验设备 市场分析 出货量",
    "水泥检测仪器 行业现状 龙头企业",
    "试验检测仪器 行业报告 市场数据",
    "仪器仪表 市场规模 分析报告 2025",
    "科学仪器 行业研究 市场趋势",
    "建材行业稳增长 工作方案 市场规模",
    "建筑检测 市场分析 细分领域",
    "材料测试仪器 市场报告 数据",
    "检验检测 行业报告 市场规模 2025",
    "实验室仪器 市场分析 数据",
    "第三方检测 行业现状 市场",
]

# ── 行业关键词（用于过滤非相关文章）──
INDUSTRY_KEYWORDS = [
    "检测仪", "检测器", "检测设备", "检测仪器", "检验仪", "试验仪",
    "市场规模", "市场分析", "行业报告", "行业数据", "市场数据",
    "仪器", "仪表", "设备", "建材", "水泥", "建筑材料", "实验室",
    "行业现状", "竞争格局", "龙头企业", "出货量", "渗透率", "增长率",
    "市场报告", "行业研究", "第三方检测", "科学仪器", "分析报告",
]


def safe_filename(title: str) -> str:
    """将标题转为安全文件名"""
    name = re.sub(r'[\\/:*?"<>|]', '_', title)
    name = name[:80].strip()
    return name or "untitled"


def _fetch_html(url: str) -> tuple[str | None, str | None]:
    """获取HTML内容"""
    try:
        resp = requests.get(url, headers=HEADERS, timeout=TIMEOUT)
        resp.encoding = resp.apparent_encoding or "utf-8"
        if resp.status_code == 200:
            return resp.text, None
        return None, f"HTTP {resp.status_code}"
    except Exception as e:
        return None, str(e)


def _extract_body(html: str, url: str) -> str:
    """提取文章正文"""
    try:
        # 方法1: trafilatura
        downloaded = trafilatura.fetch_url(url)
        if downloaded:
            text = trafilatura.extract(downloaded, include_comments=False, include_tables=False, output_format="txt")
            if text and len(text.strip()) > MIN_BODY_LEN:
                return text.strip()

        # 方法2: 直接HTML提取
        text = trafilatura.extract(html, include_comments=False, include_tables=False, output_format="txt")
        if text and len(text.strip()) > MIN_BODY_LEN:
            return text.strip()

        # 方法3: readability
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

        # 方法4: BeautifulSoup选择器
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
    """检查文本是否包含数字数据"""
    # 匹配金额、百分比、数量等
    patterns = [
        r'\d+\.?\d*\s*[亿万元]',  # 金额
        r'\d+\.?\d*\s*%',  # 百分比
        r'\d+\.?\d*\s*[万吨亿件台个]',  # 单位数量
        r'\d+\.?\d*\s*[增长率|增速|增幅|下降|增长]',  # 增长数据
    ]
    for p in patterns:
        if re.search(p, text):
            return True
    return False


def _check_title_ratio(text: str) -> float:
    """检查章节标题行占比（判断是否是大纲凑数文章）"""
    lines = [l.strip() for l in text.split('\n') if l.strip()]
    if not lines:
        return 0
    # 短行（小于15字）可能是标题
    short_lines = sum(1 for l in lines if len(l) < 15)
    return short_lines / len(lines)


def search_baidu(query: str, max_results: int = 10) -> list[dict]:
    """使用百度搜索获取文章链接"""
    results = []
    try:
        # 尝试使用百度搜索API
        url = f"https://www.baidu.com/s?wd={requests.utils.quote(query)}&rn={max_results}"
        html, err = _fetch_html(url)
        if not html:
            print(f"  百度搜索失败: {err}")
            return results

        soup = BeautifulSoup(html, "lxml")
        for item in soup.select("h3.t a, .c-title a, .result a"):
            href = item.get("href", "")
            title = item.get_text(strip=True)
            if href and title and "baidu" not in href:
                results.append({
                    "title": title,
                    "url": href,
                    "source": "百度",
                })
            if len(results) >= max_results:
                break

        # 备用：通用搜索结果
        for item in soup.select("a[href*='http']"):
            href = item.get("href", "")
            if "baidu.com" not in href and len(href) > 20:
                title = item.get_text(strip=True)
                if title and len(title) > 10:
                    results.append({
                        "title": title,
                        "url": href,
                        "source": "百度",
                    })
                if len(results) >= max_results:
                    break

    except Exception as e:
        print(f"  搜索异常: {e}")
    return results[:max_results]


def search_bing(query: str, max_results: int = 10) -> list[dict]:
    """使用Bing搜索"""
    results = []
    try:
        url = f"https://cn.bing.com/search?q={requests.utils.quote(query)}&count={max_results}"
        html, err = _fetch_html(url)
        if not html:
            return results

        soup = BeautifulSoup(html, "lxml")
        for item in soup.select("li.b_algo h2 a, .b_title a"):
            href = item.get("href", "")
            title = item.get_text(strip=True)
            if href and title:
                results.append({
                    "title": title,
                    "url": href,
                    "source": "Bing",
                })
            if len(results) >= max_results:
                break
    except:
        pass
    return results[:max_results]


def search_360(query: str, max_results: int = 10) -> list[dict]:
    """使用360搜索"""
    results = []
    try:
        url = f"https://www.so.com/s?q={requests.utils.quote(query)}&pn=1&rn={max_results}"
        html, err = _fetch_html(url)
        if not html:
            return results

        soup = BeautifulSoup(html, "lxml")
        for item in soup.select("h3 a"):
            href = item.get("href", "")
            title = item.get_text(strip=True)
            if href and title and "so.com" not in href:
                results.append({
                    "title": title,
                    "url": href,
                    "source": "360搜索",
                })
            if len(results) >= max_results:
                break
    except:
        pass
    return results[:max_results]


def _is_relevant(title: str, body: str = "") -> bool:
    """判断文章是否与行业相关"""
    text = (title + " " + body).lower()
    count = sum(1 for kw in INDUSTRY_KEYWORDS if kw.lower() in text)
    return count >= 1


def process_article(article: dict, idx: int, total: int) -> dict | None:
    """处理单个文章：提取正文、检查质量、保存"""
    url = article.get("url", "")
    title = article.get("title", "")

    if not url or not title:
        return None

    print(f"  [{idx}/{total}] 提取: {title[:50]}...")

    html, err = _fetch_html(url)
    if not html:
        print(f"    失败: {err}")
        return None

    body = _extract_body(html, url)
    if not body or len(body) < MIN_BODY_LEN:
        print(f"    正文过短，跳过")
        return None

    # 检查标题占比（大纲凑数）
    title_ratio = _check_title_ratio(body)
    if title_ratio >= SKIP_TITLE_RATIO:
        print(f"    章节标题占比{title_ratio:.1%}过高，跳过")
        return None

    # 检查是否包含数字数据
    if not _has_numbers(body):
        print(f"    无具体数据，跳过")
        return None

    # 检查行业相关性
    if not _is_relevant(title, body):
        print(f"    非相关行业，跳过")
        return None

    print(f"    成功 ({len(body)} 字)")

    return {
        "title": title,
        "url": url,
        "source": article.get("source", "未知"),
        "body": body,
        "saved_at": date.today().isoformat(),
    }


def save_article(article: dict, output_dir: str) -> str:
    """保存文章为MD文件"""
    title = article["title"]
    filename = safe_filename(title) + ".md"
    filepath = os.path.join(output_dir, filename)

    # 避免重复
    if os.path.exists(filepath):
        base = safe_filename(title)
        filename = f"{base}_{int(time.time())}.md"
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
    print("建材/检测仪器行业文章搜集")
    print("=" * 60)

    # 确保输出目录存在
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    print(f"输出目录: {OUTPUT_DIR}\n")

    all_articles = []
    seen_urls = set()

    # 搜索文章
    print("【第一阶段】多引擎搜索文章\n")
    for i, query in enumerate(SEARCH_QUERIES, 1):
        print(f"[{i}/{len(SEARCH_QUERIES)}] 搜索: {query}")

        results = []

        # 多引擎搜索
        for engine_name, search_fn in [
            ("百度", search_baidu),
            ("360", search_360),
            ("Bing", search_bing),
        ]:
            try:
                items = search_fn(query, max_results=8)
                for item in items:
                    if item["url"] not in seen_urls:
                        results.append(item)
                        seen_urls.add(item["url"])
                time.sleep(1)  # 避免过于频繁
            except Exception as e:
                print(f"  {engine_name}搜索失败: {e}")

        print(f"  获取到 {len(results)} 条新链接")
        all_articles.extend(results)

    # 去重
    unique_articles = []
    unique_urls = set()
    for art in all_articles:
        if art["url"] not in unique_urls:
            unique_urls.add(art["url"])
            unique_articles.append(art)

    print(f"\n共获取 {len(unique_articles)} 篇唯一文章\n")

    # 提取正文
    print("【第二阶段】提取正文并过滤\n")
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
                print(f"  处理异常: {e}")

    print(f"\n有效文章: {len(valid_articles)} 篇\n")

    # 保存文章
    print("【第三阶段】保存文章\n")
    saved_count = 0
    failed_count = 0

    for art in valid_articles:
        try:
            filepath = save_article(art, OUTPUT_DIR)
            print(f"  [保存] {os.path.basename(filepath)}")
            saved_count += 1
        except Exception as e:
            print(f"  [失败] {art['title'][:30]}... : {e}")
            failed_count += 1

    print(f"\n{'=' * 60}")
    print(f"完成！保存 {saved_count} 篇，失败 {failed_count} 篇")
    print(f"输出目录: {OUTPUT_DIR}")
    print("=" * 60)

    # 生成汇总
    summary_file = os.path.join(OUTPUT_DIR, "_summary.json")
    summary = {
        "total_searched": len(unique_articles),
        "valid_articles": len(valid_articles),
        "saved": saved_count,
        "failed": failed_count,
        "articles": [{
            "title": a["title"],
            "url": a["url"],
            "source": a["source"],
        } for a in valid_articles]
    }
    with open(summary_file, "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)
    print(f"汇总文件: {summary_file}")


if __name__ == "__main__":
    main()