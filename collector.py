"""
collector.py - 行业研究热点采集模块
从行业研究类网站采集热点新闻和行业动态
"""

import requests
from bs4 import BeautifulSoup
import json
import time
import re
import os
import sys
import threading
import textwrap
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime
from typing import Optional, Callable

# ── 速率限制器（每域名请求间隔控制，线程安全） ──

class RateLimiter:
    """Per-domain request throttle with configurable intervals."""
    def __init__(self, default_interval: float = 1.5):
        self._default_interval = default_interval
        self._last_access: dict[str, float] = defaultdict(float)
        self._intervals: dict[str, float] = {}
        self._lock = threading.Lock()

    def set_interval(self, domain: str, interval: float) -> None:
        self._intervals[domain] = interval

    def wait(self, domain: str) -> None:
        interval = self._intervals.get(domain, self._default_interval)
        with self._lock:
            elapsed = time.time() - self._last_access.get(domain, 0.0)
            if elapsed < interval:
                time.sleep(interval - elapsed)
            self._last_access[domain] = time.time()


# ── 翻页采集辅助函数（多页并发） ──

def _fetch_pages_concurrent(
    page_urls: list[tuple[str, int]],
    parse_page: Callable[[str, int], list[dict]],
    domain: str,
    rate_limiter: RateLimiter,
    max_concurrent: int = 3,
) -> list[dict]:
    """并发拉取多页内容，已自动去重。"""
    results: list[dict] = []
    seen_titles: set[str] = set()
    seen_urls: set[str] = set()

    def _fetch_one(url: str, page_num: int) -> list[dict]:
        rate_limiter.wait(domain)
        html = _request(url)
        if not html:
            return []
        try:
            return parse_page(html, page_num)
        except Exception as e:
            print(f"  [解析失败] 第{page_num}页: {e}")
            return []

    with ThreadPoolExecutor(max_workers=max_concurrent) as executor:
        futures = {executor.submit(_fetch_one, url, pn): pn for url, pn in page_urls}
        for future in as_completed(futures):
            pn = futures[future]
            try:
                page_articles = future.result()
            except Exception as e:
                print(f"  [异常] 第{pn}页: {e}")
                continue
            for art in page_articles:
                key = art["title"]
                url_key = art["url"]
                if key not in seen_titles and url_key not in seen_urls:
                    seen_titles.add(key)
                    seen_urls.add(url_key)
                    results.append(art)

    return results


HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "zh-CN,zh;q=0.9",
}
TIMEOUT = 15
REQUEST_DELAY = 1.5
MAX_ARTICLES_PER_SOURCE = 500

# 全局速率限制器
_rate_limiter = RateLimiter(default_interval=REQUEST_DELAY)


def _request(url: str, headers: Optional[dict] = None, encoding: Optional[str] = None) -> Optional[str]:
    try:
        h = {**HEADERS, **(headers or {})}
        resp = requests.get(url, headers=h, timeout=TIMEOUT)
        resp.encoding = encoding or resp.apparent_encoding or "utf-8"
        if resp.status_code == 200:
            return resp.text
    except Exception as e:
        print(f"  [请求失败] {url} - {e}")
    return None


# ── 新闻标题过滤 ──
NOISE_TITLES = {
    "首页", "下一页", "上一页", "返回", "更多", "登录", "注册",
    "关于我们", "联系我们", "广告服务", "友情链接",
}


def _is_valid_title(text: str) -> bool:
    text = text.strip()
    if len(text) < 6:
        return False
    if text in NOISE_TITLES:
        return False
    # 导航类文本（纯英文/数字/标点）
    if re.match(r"^[\d\s\-/•·,.;:!?()（）\[\]【】]+$", text):
        return False
    # 纯英文标题（T恤、iPhone等短词产品名不是行业关键词）
    if re.match(r"^[a-zA-Z0-9\s\-]+$", text) and len(text) < 15:
        return False
    return True


# ──────────────────────────────────────────────
# 数据源1: 36氪 - 快讯 (行业动态/科技商业)
# ──────────────────────────────────────────────

def fetch_36kr_news(
    max_pages: int = 3,
    rate_limiter: RateLimiter | None = None,
) -> list[dict]:
    """从36氪快讯页获取最新行业动态，支持翻页"""
    DOMAIN = "36kr.com"
    rl = rate_limiter or _rate_limiter
    rl.set_interval(DOMAIN, 2.0)

    def parse_page(html: str, page_num: int) -> list[dict]:
        soup = BeautifulSoup(html, "lxml")
        items = []
        seen = set()
        for item in soup.select("a[href*='/newsflashes/']"):
            title = item.get_text(strip=True)
            href = item.get("href", "")
            if _is_valid_title(title) and title not in seen:
                seen.add(title)
                full_url = f"https://36kr.com{href}" if href.startswith("/") else href
                items.append({"title": title, "summary": title, "url": full_url, "source": "36氪", "time": ""})
        for item in soup.select("a.article-item-title"):
            title = item.get_text(strip=True)
            href = item.get("href", "")
            if _is_valid_title(title) and title not in seen:
                seen.add(title)
                full_url = f"https://36kr.com{href}" if href.startswith("/") else href
                items.append({"title": title, "summary": title, "url": full_url, "source": "36氪", "time": ""})
        return items

    page_urls = [(f"https://36kr.com/newsflashes?page={p}", p) for p in range(1, max_pages + 1)]
    articles = _fetch_pages_concurrent(page_urls, parse_page, DOMAIN, rl)
    return articles[:MAX_ARTICLES_PER_SOURCE]


# ──────────────────────────────────────────────
# 数据源2: 界面新闻 - 多行业频道
# ──────────────────────────────────────────────

JIEMIAN_CHANNELS = [
    (84, "科技"), (2, "财经"), (125, "消费"),
    (46, "医疗"), (5, "汽车"), (7, "地产"),
]


def fetch_jiemian_channel(
    channel_id: int,
    channel_name: str,
    max_pages: int = 3,
    rate_limiter: RateLimiter | None = None,
) -> list[dict]:
    """从界面新闻指定频道获取新闻，支持翻页"""
    DOMAIN = "jiemian.com"
    rl = rate_limiter or _rate_limiter
    rl.set_interval(DOMAIN, 1.5)

    def parse_page(html: str, page_num: int) -> list[dict]:
        soup = BeautifulSoup(html, "lxml")
        items = []
        for a in soup.select("a[href*='/article/']"):
            title = a.get_text(strip=True)
            href = a.get("href", "")
            if _is_valid_title(title):
                full_url = href if href.startswith("http") else f"https://www.jiemian.com{href}"
                items.append({"title": title, "summary": title, "url": full_url, "source": "界面新闻", "time": ""})
        return items

    page_urls = [
        (f"https://www.jiemian.com/lists/{channel_id}.html", 1),
    ] + [
        (f"https://www.jiemian.com/lists/{channel_id}_{p}.html", p) for p in range(2, max_pages + 1)
    ]
    articles = _fetch_pages_concurrent(page_urls, parse_page, DOMAIN, rl)
    return articles[:MAX_ARTICLES_PER_SOURCE]


# ──────────────────────────────────────────────
# 数据源3: IT之家 - 科技/数码/互联网
# ──────────────────────────────────────────────

def fetch_ithome_news(
    max_pages: int = 3,
    rate_limiter: RateLimiter | None = None,
) -> list[dict]:
    """从IT之家获取最新科技新闻，支持翻页"""
    DOMAIN = "ithome.com"
    rl = rate_limiter or _rate_limiter
    rl.set_interval(DOMAIN, 1.5)

    def parse_page(html: str, page_num: int) -> list[dict]:
        soup = BeautifulSoup(html, "lxml")
        items = []
        for a in soup.select("a[href*='ithome.com']"):
            title = a.get_text(strip=True)
            href = a.get("href", "")
            if _is_valid_title(title):
                full_url = href if href.startswith("http") else f"https://www.ithome.com{href}"
                items.append({"title": title, "summary": title, "url": full_url, "source": "IT之家", "time": ""})
        return items

    page_urls = [(f"https://www.ithome.com/list/{p}.html", p) for p in range(1, max_pages + 1)]
    articles = _fetch_pages_concurrent(page_urls, parse_page, DOMAIN, rl)
    return articles[:MAX_ARTICLES_PER_SOURCE]


# ──────────────────────────────────────────────
# 数据源4: 证券时报 - 政策/宏观
# ──────────────────────────────────────────────

def fetch_stcn_news(
    max_pages: int = 3,
    rate_limiter: RateLimiter | None = None,
) -> list[dict]:
    """从证券时报网获取重要新闻，支持翻页"""
    DOMAIN = "stcn.com"
    rl = rate_limiter or _rate_limiter
    rl.set_interval(DOMAIN, 1.5)

    def parse_page(html: str, page_num: int) -> list[dict]:
        soup = BeautifulSoup(html, "lxml")
        items = []
        for a in soup.select("a[href*='/article/']"):
            title = a.get_text(strip=True)
            href = a.get("href", "")
            if _is_valid_title(title):
                full_url = href if href.startswith("http") else f"https://www.stcn.com{href}"
                items.append({"title": title, "summary": title, "url": full_url, "source": "证券时报", "time": ""})
        return items

    page_urls = [(f"https://www.stcn.com/article/list.html?page={p}", p) for p in range(1, max_pages + 1)]
    articles = _fetch_pages_concurrent(page_urls, parse_page, DOMAIN, rl)
    return articles[:MAX_ARTICLES_PER_SOURCE]


# ──────────────────────────────────────────────
# 数据源5: 每日经济新闻 - 财经/商业
# ──────────────────────────────────────────────

def fetch_nbd_news(
    max_pages: int = 3,
    rate_limiter: RateLimiter | None = None,
) -> list[dict]:
    """从每日经济新闻获取财经新闻"""
    DOMAIN = "nbd.com.cn"
    rl = rate_limiter or _rate_limiter
    rl.set_interval(DOMAIN, 1.5)

    def parse_page(html: str, page_num: int) -> list[dict]:
        soup = BeautifulSoup(html, "lxml")
        items = []
        for a in soup.select("a[href*='/articles/']"):
            title = a.get_text(strip=True)
            href = a.get("href", "")
            if _is_valid_title(title):
                full_url = href if href.startswith("http") else f"https://www.nbd.com.cn{href}"
                items.append({"title": title, "summary": title, "url": full_url, "source": "每日经济新闻", "time": ""})
        return items

    page_urls = [(f"https://www.nbd.com.cn/columns/{p}/", p) for p in range(1, max_pages + 1)]
    articles = _fetch_pages_concurrent(page_urls, parse_page, DOMAIN, rl)
    return articles[:MAX_ARTICLES_PER_SOURCE]


# ──────────────────────────────────────────────
# 数据源6: 东方财富 - 财经要闻
# ──────────────────────────────────────────────

def fetch_eastmoney_news(
    max_pages: int = 3,
    rate_limiter: RateLimiter | None = None,
) -> list[dict]:
    """从东方财富要闻获取财经新闻"""
    DOMAIN = "eastmoney.com"
    rl = rate_limiter or _rate_limiter
    rl.set_interval(DOMAIN, 2.0)

    def parse_page(html: str, page_num: int) -> list[dict]:
        soup = BeautifulSoup(html, "lxml")
        items = []
        for a in soup.select("a[href*='//finance.eastmoney.com/a/']"):
            title = a.get_text(strip=True)
            href = a.get("href", "")
            if _is_valid_title(title):
                full_url = href if href.startswith("http") else f"https:{href}"
                items.append({"title": title, "summary": title, "url": full_url, "source": "东方财富", "time": ""})
        return items

    page_urls = [(f"https://finance.eastmoney.com/a/czqyw_{p}.html", p) for p in range(1, max_pages + 1)]
    page_urls[0] = ("https://finance.eastmoney.com/a/czqyw.html", 1)  # 第一页无序号
    articles = _fetch_pages_concurrent(page_urls, parse_page, DOMAIN, rl)
    return articles[:MAX_ARTICLES_PER_SOURCE]


# ──────────────────────────────────────────────
# 数据源7: 新浪财经 - 滚动新闻（JSON API）
# ──────────────────────────────────────────────

def fetch_sina_news(
    max_pages: int = 3,
    rate_limiter: RateLimiter | None = None,
) -> list[dict]:
    """从新浪财经滚动新闻API获取（JSON接口，稳定可靠）"""
    DOMAIN = "sina.com.cn"
    rl = rate_limiter or _rate_limiter
    rl.set_interval(DOMAIN, 2.0)

    items = []
    for p in range(1, max_pages + 1):
        try:
            rl.wait(DOMAIN)
            url = f"https://feed.mix.sina.com.cn/api/roll/get?pageid=153&lid=2509&k=&num=50&page={p}"
            resp = requests.get(url, headers=HEADERS, timeout=TIMEOUT)
            if resp.status_code != 200:
                continue
            data = resp.json()
            for entry in data.get("result", {}).get("data", []):
                title = (entry.get("title") or "").strip()
                if _is_valid_title(title):
                    items.append({
                        "title": title,
                        "summary": entry.get("intro", title),
                        "url": entry.get("url", ""),
                        "source": "新浪财经",
                        "time": entry.get("ctime", ""),
                    })
        except Exception as e:
            print(f"  [新浪财经API] 第{p}页: {e}")
            continue

    return items[:MAX_ARTICLES_PER_SOURCE]


# ──────────────────────────────────────────────
# 数据源8: 第一财经 - 商业新闻
# ──────────────────────────────────────────────

def fetch_yicai_news(
    max_pages: int = 3,
    rate_limiter: RateLimiter | None = None,
) -> list[dict]:
    """从第一财经获取商业新闻"""
    DOMAIN = "yicai.com"
    rl = rate_limiter or _rate_limiter
    rl.set_interval(DOMAIN, 1.5)

    def parse_page(html: str, page_num: int) -> list[dict]:
        soup = BeautifulSoup(html, "lxml")
        items = []
        seen = set()
        for a in soup.select("a[href*='/news/']"):
            title = a.get_text(strip=True)
            href = a.get("href", "")
            if _is_valid_title(title) and title not in seen:
                seen.add(title)
                full_url = href if href.startswith("http") else f"https://www.yicai.com{href}"
                items.append({"title": title, "summary": title, "url": full_url, "source": "第一财经", "time": ""})
        return items

    page_urls = [(f"https://www.yicai.com/news/index_{p}.html", p) for p in range(1, max_pages + 1)]
    page_urls[0] = ("https://www.yicai.com/news/", 1)
    articles = _fetch_pages_concurrent(page_urls, parse_page, DOMAIN, rl)
    return articles[:MAX_ARTICLES_PER_SOURCE]


# ──────────────────────────────────────────────
# 数据源9: 澎湃新闻 - 财经频道
# ──────────────────────────────────────────────

def fetch_thepaper_news(
    max_pages: int = 3,
    rate_limiter: RateLimiter | None = None,
) -> list[dict]:
    """从澎湃新闻财经频道获取新闻"""
    DOMAIN = "thepaper.cn"
    rl = rate_limiter or _rate_limiter
    rl.set_interval(DOMAIN, 1.5)

    def parse_page(html: str, page_num: int) -> list[dict]:
        soup = BeautifulSoup(html, "lxml")
        items = []
        for a in soup.select("a[href*='/newsDetail_']"):
            title = a.get_text(strip=True)
            href = a.get("href", "")
            if _is_valid_title(title):
                full_url = href if href.startswith("http") else f"https://www.thepaper.cn{href}"
                items.append({"title": title, "summary": title, "url": full_url, "source": "澎湃新闻", "time": ""})
        return items

    page_urls = [(f"https://www.thepaper.cn/list_25433?page={p}", p) for p in range(1, max_pages + 1)]
    articles = _fetch_pages_concurrent(page_urls, parse_page, DOMAIN, rl)
    return articles[:MAX_ARTICLES_PER_SOURCE]


# ──────────────────────────────────────────────
# 数据源11: 同花顺 - 财经综合
# ──────────────────────────────────────────────

def fetch_10jqka_news(
    max_pages: int = 3,
    rate_limiter: RateLimiter | None = None,
) -> list[dict]:
    """从同花顺获取财经新闻"""
    DOMAIN = "10jqka.com.cn"
    rl = rate_limiter or _rate_limiter
    rl.set_interval(DOMAIN, 1.5)

    def parse_page(html: str, page_num: int) -> list[dict]:
        soup = BeautifulSoup(html, "lxml")
        items = []
        for a in soup.find_all("a"):
            href = a.get("href", "") or ""
            title = a.get_text(strip=True)
            if _is_valid_title(title) and ("10jqka" in href or "/news/" in href or "/c/" in href):
                full_url = href if href.startswith("http") else f"https:{href}"
                items.append({"title": title, "summary": title, "url": full_url, "source": "同花顺", "time": ""})
        return items

    page_urls = [(f"https://www.10jqka.com.cn/", 1)]
    if max_pages > 1:
        page_urls += [(f"https://www.10jqka.com.cn/news/list_{p}.shtml", p) for p in range(2, max_pages + 1)]
    articles = _fetch_pages_concurrent(page_urls, parse_page, DOMAIN, rl)
    return articles[:MAX_ARTICLES_PER_SOURCE]


# ──────────────────────────────────────────────
# 数据源12: 金融界 - 财经新闻
# ──────────────────────────────────────────────

def fetch_jrj_news(
    max_pages: int = 3,
    rate_limiter: RateLimiter | None = None,
) -> list[dict]:
    """从金融界获取财经新闻"""
    DOMAIN = "jrj.com.cn"
    rl = rate_limiter or _rate_limiter
    rl.set_interval(DOMAIN, 1.5)

    def parse_page(html: str, page_num: int) -> list[dict]:
        soup = BeautifulSoup(html, "lxml")
        items = []
        for a in soup.find_all("a"):
            href = a.get("href", "") or ""
            title = a.get_text(strip=True)
            if _is_valid_title(title) and ("jrj.com.cn" in href or "/news/" in href):
                full_url = href if href.startswith("http") else f"https:{href}"
                items.append({"title": title, "summary": title, "url": full_url, "source": "金融界", "time": ""})
        return items

    page_urls = [(f"https://www.jrj.com.cn/", 1)]
    if max_pages > 1:
        page_urls += [(f"https://finance.jrj.com.cn/list/news_{p}.shtml", p) for p in range(2, max_pages + 1)]
    articles = _fetch_pages_concurrent(page_urls, parse_page, DOMAIN, rl)
    return articles[:MAX_ARTICLES_PER_SOURCE]


# ──────────────────────────────────────────────
# 数据源13: 网易财经 - 财经要闻
# ──────────────────────────────────────────────

def fetch_money163_news(
    max_pages: int = 3,
    rate_limiter: RateLimiter | None = None,
) -> list[dict]:
    """从网易财经获取要闻"""
    DOMAIN = "money.163.com"
    rl = rate_limiter or _rate_limiter
    rl.set_interval(DOMAIN, 1.5)

    def parse_page(html: str, page_num: int) -> list[dict]:
        soup = BeautifulSoup(html, "lxml")
        items = []
        for a in soup.find_all("a"):
            href = a.get("href", "") or ""
            title = a.get_text(strip=True)
            if _is_valid_title(title) and ("money.163.com" in href or "/news/" in href):
                full_url = href if href.startswith("http") else f"https:{href}"
                items.append({"title": title, "summary": title, "url": full_url, "source": "网易财经", "time": ""})
        return items

    page_urls = [(f"https://money.163.com/", 1)]
    if max_pages > 1:
        page_urls += [(f"https://money.163.com/special/00252G50/news_{p}.html", p) for p in range(2, max_pages + 1)]
    articles = _fetch_pages_concurrent(page_urls, parse_page, DOMAIN, rl)
    return articles[:MAX_ARTICLES_PER_SOURCE]


# ──────────────────────────────────────────────
# 数据源10: 财联社 - 金融快讯
# ──────────────────────────────────────────────

def fetch_cls_news(
    max_pages: int = 3,
    rate_limiter: RateLimiter | None = None,
) -> list[dict]:
    """从财联社获取金融快讯（尝试JSON API）"""
    DOMAIN = "cls.cn"
    rl = rate_limiter or _rate_limiter
    rl.set_interval(DOMAIN, 2.0)

    # 尝试用JSON API获取
    try:
        rl.wait(DOMAIN)
        api_url = "https://www.cls.cn/v1/roll/get_roll_list?app=CailianpressWeb&os=web&sv=8.4.0&rn=40"
        resp = requests.get(api_url, headers=HEADERS, timeout=TIMEOUT)
        if resp.status_code == 200:
            data = resp.json()
            items = []
            for roll in data.get("data", {}).get("roll_data", []):
                title = roll.get("title", "").strip()
                if _is_valid_title(title):
                    items.append({
                        "title": title,
                        "summary": roll.get("content", title),
                        "url": f"https://www.cls.cn/detail/{roll.get('id', '')}",
                        "source": "财联社",
                        "time": roll.get("ctime", ""),
                    })
            if items:
                return items[:MAX_ARTICLES_PER_SOURCE]
    except Exception as e:
        print(f"  [财联社API] {e}")

    # 备用：HTML解析
    def parse_page(html: str, page_num: int) -> list[dict]:
        soup = BeautifulSoup(html, "lxml")
        items = []
        for a in soup.select("a[href*='/detail/']"):
            title = a.get_text(strip=True)
            href = a.get("href", "")
            if _is_valid_title(title):
                full_url = href if href.startswith("http") else f"https://www.cls.cn{href}"
                items.append({"title": title, "summary": title, "url": full_url, "source": "财联社", "time": ""})
        return items

    page_urls = [(f"https://www.cls.cn/telegraph?page={p}", p) for p in range(1, min(max_pages, 2) + 1)]
    articles = _fetch_pages_concurrent(page_urls, parse_page, DOMAIN, rl)
    return articles[:MAX_ARTICLES_PER_SOURCE]


# ── 正文提取 ──
# 使用子进程模式（正文提取在独立进程中运行，避免 C 扩展层崩溃拖垮主服务）

import subprocess, json, tempfile, textwrap

BODY_FETCH_WORKERS = 8
BODY_RATE_LIMIT = 1.0

# 正文提取子进程脚本
_BODY_WORKER_SCRIPT = textwrap.dedent(r'''
import sys, os, json, time, re, threading, urllib.request
sys.stdout.reconfigure(encoding="utf-8")
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed

import trafilatura
import readability
from bs4 import BeautifulSoup as _BS

BODY_RATE_LIMIT = 1.0
BODY_FETCH_WORKERS = 8

class RateLimiter:
    def __init__(self, interval):
        self.interval = interval
        self._last = defaultdict(float)
        self._lock = threading.Lock()
    def wait(self, domain):
        with self._lock:
            elapsed = time.time() - self._last.get(domain, 0.0)
            if elapsed < self.interval:
                time.sleep(self.interval - elapsed)
            self._last[domain] = time.time()

limiter = RateLimiter(BODY_RATE_LIMIT)

def _fetch_url(url):
    """Fetch HTML with proper headers, return (html, error_msg)."""
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36"}
    try:
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=15) as resp:
            html = resp.read().decode("utf-8", errors="replace")
            return html, None
    except Exception as e:
        return None, str(e)

def _extract_bs4(html):
    """Fallback: use BeautifulSoup with common article selectors."""
    try:
        soup = _BS(html, "lxml")
        # Remove non-content elements
        for tag in soup.find_all(["script", "style", "nav", "header", "footer", "aside"]):
            tag.decompose()
        # Try common content selectors
        for sel in ["article", ".article-content", ".article", "#content", ".content", ".post-content", ".main-content", ".news-content", ".detail-content", ".text-content", ".rich_media_content", ".article-body"]:
            el = soup.select_one(sel)
            if el:
                text = el.get_text(separator="\n", strip=True)
                if len(text) > 100:
                    return text
        # Fallback: get body text
        body = soup.find("body")
        if body:
            text = body.get_text(separator="\n", strip=True)
            if len(text) > 100:
                return text
    except:
        pass
    return ""

def extract(url):
    try:
        m = re.search(r"https?://([^/]+)", url)
        if m:
            limiter.wait(m.group(1))

        html, err = _fetch_url(url)
        if not html:
            return ""

        # 方法1: readability-lxml 提取（对中文新闻支持好）
        try:
            doc = readability.Document(html)
            summary_html = doc.summary()
            if summary_html:
                soup = _BS(summary_html, "lxml")
                text = soup.get_text(separator="\n", strip=True)
                if len(text) > 100:
                    return text
        except:
            pass

        # 方法2: trafilatura 本地提取（传入已有HTML）
        text = trafilatura.extract(html, include_comments=False, include_tables=False, no_fallback=False, output_format="txt")
        if text and text.strip() and len(text.strip()) > 100:
            return text.strip()

        # 方法3: BeautifulSoup 通用选择器提取
        text = _extract_bs4(html)
        if text:
            return text

        return ""
    except:
        return ""

def main():
    input_path = sys.argv[1]
    output_path = sys.argv[2]
    progress_path = sys.argv[3] if len(sys.argv) > 3 else None
    with open(input_path, "r", encoding="utf-8") as f:
        data = json.load(f)
    articles = data["articles"]
    total = len(articles)

    results = [None] * total
    with ThreadPoolExecutor(max_workers=BODY_FETCH_WORKERS) as executor:
        future_map = {}
        for i, art in enumerate(articles):
            url = art.get("url", "")
            if url:
                future = executor.submit(extract, url)
                future_map[future] = i
            else:
                results[i] = ""

        done_count = 0
        for future in as_completed(future_map):
            idx = future_map[future]
            results[idx] = future.result() or ""
            done_count += 1
            if progress_path:
                try:
                    with open(progress_path, "w", encoding="utf-8") as pf:
                        json.dump({"current": done_count, "total": total, "done": done_count >= total}, pf)
                except:
                    pass

    for i, art in enumerate(articles):
        if results[i] is not None:
            art["body"] = results[i]

    if progress_path:
        try:
            with open(progress_path, "w", encoding="utf-8") as pf:
                json.dump({"current": total, "total": total, "done": True}, pf)
        except:
            pass
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump({"articles": articles}, f, ensure_ascii=False)

if __name__ == "__main__":
    main()
''')


def _quick_title_scan(titles_text: str) -> set[str]:
    """对标题做快速 TF-IDF 扫描找热词。"""
    hot_words: set[str] = set()
    try:
        import jieba.analyse as ja
        for w, _ in ja.extract_tags(titles_text, topK=50, withWeight=True):
            w = w.strip()
            if len(w) >= 2:
                hot_words.add(w)
    except Exception as e:
        print(f"  [热词扫描失败] {e}")
    return hot_words


def enrich_articles_with_bodies(
    news_list: list[dict],
    max_articles: int = None,
    progress_callback: Callable = None,
) -> list[dict]:
    """
    全量/限量正文提取流程（子进程模式）：
    对所有文章抓取正文，不经过热词筛选（隔离 C 扩展崩溃风险）。
    max_articles = None 表示全部提取，=N 表示最多提取 N 篇。
    """
    for art in news_list:
        art["body"] = ""

    # ── 筛选有有效 URL 的文章 ──
    candidates = [art for art in news_list if art.get("url") and len(art.get("url", "")) >= 10]
    if not candidates:
        print("  [正文提取] 无有效 URL 的文章")
        return news_list

    if max_articles is not None and max_articles > 0:
        candidates = candidates[:max_articles]

    print(f"  [正文提取] 共 {len(candidates)} 篇待提取")

    # ── Step 3: 子进程正文提取 ──
    import uuid, subprocess, tempfile
    tag = uuid.uuid4().hex[:8]
    input_path = os.path.join(tempfile.gettempdir(), f"_body_input_{tag}.json")
    output_path = os.path.join(tempfile.gettempdir(), f"_body_output_{tag}.json")
    progress_path = os.path.join(tempfile.gettempdir(), f"_body_progress_{tag}.json")

    try:
        # 序列化候选文章
        worker_data = {"articles": [{
            "url": a.get("url", ""),
            "title": a.get("title", ""),
            "source": a.get("source", ""),
            "body": ""
        } for a in candidates]}

        with open(input_path, "w", encoding="utf-8") as f:
            json.dump(worker_data, f, ensure_ascii=False)

        # 写入 worker 脚本
        worker_path = os.path.join(os.path.dirname(__file__), "_body_worker.py")
        with open(worker_path, "w", encoding="utf-8") as f:
            f.write(_BODY_WORKER_SCRIPT)

        # 进度轮询线程
        def _poll_body_progress():
            last_count = 0
            while True:
                if os.path.exists(progress_path):
                    try:
                        with open(progress_path, "r", encoding="utf-8") as pf:
                            pdata = json.load(pf)
                        current = pdata.get("current", 0)
                        total = pdata.get("total", len(candidates))
                        if current != last_count and progress_callback:
                            progress_callback(current, total)
                            last_count = current
                        if pdata.get("done"):
                            break
                    except:
                        pass
                time.sleep(1.5)

        poll_thread = threading.Thread(target=_poll_body_progress, daemon=True)
        poll_thread.start()

        # 启动子进程（传 progress_path 作为第3参数）
        result = subprocess.run(
            [sys.executable, worker_path, input_path, output_path, progress_path],
            capture_output=True, text=True, timeout=3600,  # 60 分钟超时
        )

        if result.returncode != 0:
            print(f"  正文子进程异常 (exit={result.returncode}): {result.stderr[:200]}")
        else:
            # 读取结果
            with open(output_path, "r", encoding="utf-8") as f:
                output_data = json.load(f)
            # 将 body 写回原 news_list
            url_to_body = {a["url"]: a.get("body", "") for a in output_data["articles"]}
            for art in candidates:
                url = art.get("url", "")
                if url in url_to_body and url_to_body[url]:
                    art["body"] = url_to_body[url]

    except subprocess.TimeoutExpired:
        print("  正文子进程超时（>30分钟），跳过")
    except Exception as e:
        print(f"  正文子进程错误: {type(e).__name__}: {e}")
    finally:
        for p in [input_path, output_path, progress_path]:
            try:
                if os.path.exists(p):
                    os.remove(p)
            except:
                pass

    body_count = sum(1 for a in news_list if a.get("body"))
    print(f"  正文提取完成: 共 {body_count} 篇带正文")
    return news_list


# ──────────────────────────────────────────────
# 数据源14: 21世纪经济报道 - 财经/产经
# ──────────────────────────────────────────────

def fetch_21jingji_news(
    max_pages: int = 3,
    rate_limiter: RateLimiter | None = None,
) -> list[dict]:
    """从21世纪经济报道获取财经产经新闻"""
    DOMAIN = "21jingji.com"
    rl = rate_limiter or _rate_limiter
    rl.set_interval(DOMAIN, 1.5)

    def parse_page(html: str, page_num: int) -> list[dict]:
        soup = BeautifulSoup(html, "lxml")
        items = []
        seen = set()
        for a in soup.select("a[href*='/article/']"):
            title = a.get_text(strip=True)
            href = a.get("href", "")
            if _is_valid_title(title) and title not in seen:
                seen.add(title)
                full_url = href if href.startswith("http") else f"https://www.21jingji.com{href}"
                items.append({"title": title, "summary": title, "url": full_url, "source": "21世纪经济报道", "time": ""})
        return items

    page_urls = [("https://www.21jingji.com/", 1)]
    if max_pages > 1:
        page_urls += [(f"https://www.21jingji.com/channel/finance_{p}.html", p) for p in range(2, max_pages + 1)]
    articles = _fetch_pages_concurrent(page_urls, parse_page, DOMAIN, rl)
    return articles[:MAX_ARTICLES_PER_SOURCE]


# ──────────────────────────────────────────────
# 数据源15: 钛媒体 - 科技商业
# ──────────────────────────────────────────────

def fetch_tmtpost_news(
    max_pages: int = 3,
    rate_limiter: RateLimiter | None = None,
) -> list[dict]:
    """从钛媒体获取科技商业新闻"""
    DOMAIN = "tmtpost.com"
    rl = rate_limiter or _rate_limiter
    rl.set_interval(DOMAIN, 1.5)

    def parse_page(html: str, page_num: int) -> list[dict]:
        soup = BeautifulSoup(html, "lxml")
        items = []
        seen = set()
        for a in soup.find_all("a", href=True):
            href = a.get("href", "")
            title = a.get_text(strip=True)
            if re.search(r'tmtpost\.com/\d+\.html', href) and _is_valid_title(title) and title not in seen:
                seen.add(title)
                full_url = href if href.startswith("http") else f"https://www.tmtpost.com{href}"
                items.append({"title": title, "summary": title, "url": full_url, "source": "钛媒体", "time": ""})
        return items

    page_urls = [("https://www.tmtpost.com/", 1)]
    if max_pages > 1:
        page_urls += [(f"https://www.tmtpost.com/news?page={p}", p) for p in range(2, max_pages + 1)]
    articles = _fetch_pages_concurrent(page_urls, parse_page, DOMAIN, rl)
    return articles[:MAX_ARTICLES_PER_SOURCE]


# ──────────────────────────────────────────────
# 数据源16: 经济观察报 - 财经/产经
# ──────────────────────────────────────────────

def fetch_eeo_news(
    max_pages: int = 3,
    rate_limiter: RateLimiter | None = None,
) -> list[dict]:
    """从经济观察报获取财经新闻"""
    DOMAIN = "eeo.com.cn"
    rl = rate_limiter or _rate_limiter
    rl.set_interval(DOMAIN, 1.5)

    def parse_page(html: str, page_num: int) -> list[dict]:
        soup = BeautifulSoup(html, "lxml")
        items = []
        seen = set()
        for a in soup.find_all("a", href=True):
            href = a.get("href", "")
            title = a.get_text(strip=True)
            if re.search(r'/\d{4}/\d{4}/\d+\.shtml', href) and _is_valid_title(title) and title not in seen:
                seen.add(title)
                full_url = href if href.startswith("http") else f"https://www.eeo.com.cn{href}"
                items.append({"title": title, "summary": title, "url": full_url, "source": "经济观察报", "time": ""})
        return items

    page_urls = [("https://www.eeo.com.cn/", 1)]
    if max_pages > 1:
        page_urls += [(f"https://www.eeo.com.cn/news/list_{p}.shtml", p) for p in range(2, max_pages + 1)]
    articles = _fetch_pages_concurrent(page_urls, parse_page, DOMAIN, rl)
    return articles[:MAX_ARTICLES_PER_SOURCE]


# ──────────────────────────────────────────────
# 数据源17: 中国新闻网财经 - 财经/宏观
# ──────────────────────────────────────────────

def fetch_chinanews_finance(
    max_pages: int = 3,
    rate_limiter: RateLimiter | None = None,
) -> list[dict]:
    """从中国新闻网财经频道获取财经新闻"""
    DOMAIN = "chinanews.com.cn"
    rl = rate_limiter or _rate_limiter
    rl.set_interval(DOMAIN, 1.5)

    def parse_page(html: str, page_num: int) -> list[dict]:
        soup = BeautifulSoup(html, "lxml")
        items = []
        seen = set()
        for a in soup.find_all("a", href=True):
            href = a.get("href", "")
            title = a.get_text(strip=True)
            if re.search(r'/cj/\d{4}/\d{2}-\d{2}/\d+\.shtml', href) and _is_valid_title(title) and title not in seen:
                seen.add(title)
                full_url = href if href.startswith("http") else f"https://www.chinanews.com.cn{href}"
                items.append({"title": title, "summary": title, "url": full_url, "source": "中国新闻网", "time": ""})
        return items

    page_urls = [("https://www.chinanews.com.cn/finance/", 1)]
    if max_pages > 1:
        page_urls += [(f"https://www.chinanews.com.cn/finance/page_{p}.shtml", p) for p in range(2, max_pages + 1)]
    articles = _fetch_pages_concurrent(page_urls, parse_page, DOMAIN, rl)
    return articles[:MAX_ARTICLES_PER_SOURCE]


# ──────────────────────────────────────────────
# 聚合采集
# ──────────────────────────────────────────────


# ── 通用数据源工厂（减少重复代码） ──

def _make_fetcher(
    name: str,
    domain: str,
    page_urls_fn,
    link_pattern: str,
    url_prefix: str = "",
    interval: float = 1.5,
):
    """创建标准HTML新闻源采集函数。"""
    def fetcher(max_pages=3, rate_limiter=None):
        rl = rate_limiter or _rate_limiter
        rl.set_interval(domain, interval)

        def parse_page(html, page_num):
            soup = BeautifulSoup(html, "lxml")
            items = []
            seen = set()
            for a in soup.find_all("a", href=True):
                href = a.get("href", "")
                title = a.get_text(strip=True)
                if re.search(link_pattern, href) and _is_valid_title(title) and title not in seen:
                    seen.add(title)
                    full_url = href if href.startswith("http") else f"{url_prefix}{href}"
                    items.append({"title": title, "summary": title, "url": full_url, "source": name, "time": ""})
            return items

        urls = page_urls_fn(max_pages)
        return _fetch_pages_concurrent(urls, parse_page, domain, rl)[:MAX_ARTICLES_PER_SOURCE]

    return fetcher


# ── 标准翻页模式 ──

def _page_suffix(base_url: str, suffix: str = ""):
    """生成翻页URL列表：第1页用base_url，后续页加suffix模板。"""
    def fn(max_pages):
        urls = [(base_url, 1)]
        if max_pages > 1 and suffix:
            urls += [(suffix.format(p=p), p) for p in range(2, max_pages + 1)]
        return urls
    return fn


# ── 新增数据源（20个） ──

# 18: 中国经济网 - 官方财经
fetch_ce_news = _make_fetcher(
    "中国经济网", "ce.cn",
    _page_suffix("http://www.ce.cn/", "http://www.ce.cn/xwzx/gnsz/gdxw/index_{p}.shtml"),
    r'ce\.cn/.*/\d+/', url_prefix="http://www.ce.cn"
)

# 19: 人民网财经 - 官方财经
fetch_people_finance = _make_fetcher(
    "人民网财经", "people.com.cn",
    _page_suffix("http://finance.people.com.cn/", "http://finance.people.com.cn/GB/70846/index{p}.html"),
    r'finance\.people\.com\.cn/\w+/\d+/', url_prefix="http://finance.people.com.cn"
)

# 20: 证券日报 - 证券金融
fetch_zqrb_news = _make_fetcher(
    "证券日报", "zqrb.cn",
    _page_suffix("https://www.zqrb.cn/", "https://www.zqrb.cn/finance/index_{p}.html"),
    r'zqrb\.cn/.*/\d+/', url_prefix="https://www.zqrb.cn"
)

# 21: 上海证券报 - 证券金融
fetch_cnstock_news = _make_fetcher(
    "上海证券报", "cnstock.com",
    _page_suffix("https://www.cnstock.com/", "https://www.cnstock.com/news/list_{p}.html"),
    r'cnstock\.com/.*/\d+', url_prefix="https://www.cnstock.com"
)

# 22: 中国证券报 - 证券金融
fetch_cs_news = _make_fetcher(
    "中国证券报", "cs.com.cn",
    _page_suffix("https://www.cs.com.cn/", "https://www.cs.com.cn/sylm/jsbd/index_{p}.html"),
    r'cs\.com\.cn/.*/\d+', url_prefix="https://www.cs.com.cn"
)

# 23: 北京商报 - 财经商业
fetch_bbtnews_news = _make_fetcher(
    "北京商报", "bbtnews.com.cn",
    _page_suffix("https://www.bbtnews.com.cn/", "https://www.bbtnews.com.cn/news/list_{p}.html"),
    r'bbtnews\.com\.cn/\w+/\d+\.html', url_prefix="https://www.bbtnews.com.cn"
)

# 24: 华夏时报 - 财经综合
fetch_chinatimes_news = _make_fetcher(
    "华夏时报", "chinatimes.net.cn",
    _page_suffix("https://www.chinatimes.net.cn/", "https://www.chinatimes.net.cn/finance/list_{p}.html"),
    r'chinatimes\.net\.cn/.*/\d+\.html', url_prefix="https://www.chinatimes.net.cn"
)

# 25: 国际金融报 - 国际金融
fetch_gfic_news = _make_fetcher(
    "国际金融报", "gfic.cn",
    _page_suffix("https://www.gfic.cn/", "https://www.gfic.cn/news/list_{p}.html"),
    r'gfic\.cn/.*/\d+\.html', url_prefix="https://www.gfic.cn"
)

# 26: 新京报 - 综合新闻
fetch_bjnews_news = _make_fetcher(
    "新京报", "bjnews.com.cn",
    _page_suffix("https://www.bjnews.com.cn/", "https://www.bjnews.com.cn/news/list_{p}.html"),
    r'bjnews\.com\.cn/\d+/', url_prefix="https://www.bjnews.com.cn"
)

# 27: 凤凰财经 - 财经门户
fetch_ifeng_finance = _make_fetcher(
    "凤凰财经", "ifeng.com",
    _page_suffix("https://finance.ifeng.com/", "https://finance.ifeng.com/list_{p}.html"),
    r'finance\.ifeng\.com/[a-z]+/\d+\.shtml', url_prefix="https://finance.ifeng.com"
)

# 28: 搜狐财经 - 财经门户
fetch_sohu_business = _make_fetcher(
    "搜狐财经", "sohu.com",
    _page_suffix("https://business.sohu.com/", "https://business.sohu.com/index_{p}.shtml"),
    r'sohu\.com/a/\d+', url_prefix="https://business.sohu.com"
)

# 29: 观察者网 - 商业时政
fetch_guancha_news = _make_fetcher(
    "观察者网", "guancha.cn",
    _page_suffix("https://www.guancha.cn/", "https://www.guancha.cn/news/list_{p}.shtml"),
    r'guancha\.cn/.*?/\d+_\d+\.shtml', url_prefix="https://www.guancha.cn"
)

# 30: 中国经营报 - 商业经营
fetch_cb_news = _make_fetcher(
    "中国经营报", "cb.com.cn",
    _page_suffix("https://www.cb.com.cn/", "https://www.cb.com.cn/news/list_{p}.html"),
    r'cb\.com\.cn/.*/\d+\.html', url_prefix="https://www.cb.com.cn"
)

# 31: 新华网财经 - 官方财经
fetch_xinhua_finance = _make_fetcher(
    "新华网财经", "xinhuanet.com",
    _page_suffix("https://www.xinhuanet.com/fortune/", "https://www.xinhuanet.com/fortune/list_{p}.htm"),
    r'xinhuanet\.com/.*/\d+/', url_prefix="https://www.xinhuanet.com"
)

# 32: 央视网财经 - 官方财经
fetch_cctv_finance = _make_fetcher(
    "央视网财经", "cctv.com",
    _page_suffix("https://jingji.cctv.com/", "https://jingji.cctv.com/list_{p}.shtml"),
    r'jingji\.cctv\.com/\d+/', url_prefix="https://jingji.cctv.com"
)

# 33: 中国网财经 - 官方财经
fetch_china_finance = _make_fetcher(
    "中国网财经", "china.com.cn",
    _page_suffix("https://finance.china.com.cn/", "https://finance.china.com.cn/list_{p}.shtml"),
    r'finance\.china\.com\.cn/\w+/\d+', url_prefix="https://finance.china.com.cn"
)

# 34: 央广网财经 - 官方财经
fetch_cnr_finance = _make_fetcher(
    "央广网财经", "cnr.cn",
    _page_suffix("https://finance.cnr.cn/", "https://finance.cnr.cn/list_{p}.shtml"),
    r'finance\.cnr\.cn/.*/\d+', url_prefix="https://finance.cnr.cn"
)

# 35: 南方周末 - 综合新闻
fetch_infzm_news = _make_fetcher(
    "南方周末", "infzm.com",
    _page_suffix("https://www.infzm.com/", "https://www.infzm.com/list/{p}.shtml"),
    r'infzm\.com/\w+/\d+\.html', url_prefix="https://www.infzm.com"
)

# 36: 参考消息财经 - 综合财经
fetch_cankaoxiaoxi_finance = _make_fetcher(
    "参考消息财经", "cankaoxiaoxi.com",
    _page_suffix("https://www.cankaoxiaoxi.com/finance/", "https://www.cankaoxiaoxi.com/finance/list_{p}.shtml"),
    r'cankaoxiaoxi\.com/.*/\d+\.shtml', url_prefix="https://www.cankaoxiaoxi.com"
)

# 37: 时代财经 - 财经商业
fetch_timeweekly_news = _make_fetcher(
    "时代财经", "time-weekly.com",
    _page_suffix("https://www.time-weekly.com/", "https://www.time-weekly.com/news/list_{p}.html"),
    r'time-weekly\.com/.*/\d+\.html', url_prefix="https://www.time-weekly.com"
)
SOURCES = [
    ("36氪", lambda rl: fetch_36kr_news(rate_limiter=rl)),
    ("界面新闻-科技", lambda rl: fetch_jiemian_channel(84, "科技", rate_limiter=rl)),
    ("界面新闻-财经", lambda rl: fetch_jiemian_channel(2, "财经", rate_limiter=rl)),
    ("界面新闻-医疗", lambda rl: fetch_jiemian_channel(46, "医疗", rate_limiter=rl)),
    ("IT之家", lambda rl: fetch_ithome_news(rate_limiter=rl)),
    ("证券时报", lambda rl: fetch_stcn_news(rate_limiter=rl)),
    ("每日经济新闻", lambda rl: fetch_nbd_news(rate_limiter=rl)),
    ("东方财富", lambda rl: fetch_eastmoney_news(rate_limiter=rl)),
    ("新浪财经", lambda rl: fetch_sina_news(rate_limiter=rl)),
    ("第一财经", lambda rl: fetch_yicai_news(rate_limiter=rl)),
    ("澎湃新闻", lambda rl: fetch_thepaper_news(rate_limiter=rl)),
    ("财联社", lambda rl: fetch_cls_news(rate_limiter=rl)),
    ("同花顺", lambda rl: fetch_10jqka_news(rate_limiter=rl)),
    ("金融界", lambda rl: fetch_jrj_news(rate_limiter=rl)),
    ("网易财经", lambda rl: fetch_money163_news(rate_limiter=rl)),
    ("21世纪经济报道", lambda rl: fetch_21jingji_news(rate_limiter=rl)),
    ("钛媒体", lambda rl: fetch_tmtpost_news(rate_limiter=rl)),
    ("经济观察报", lambda rl: fetch_eeo_news(rate_limiter=rl)),
    ("中国新闻网", lambda rl: fetch_chinanews_finance(rate_limiter=rl)),
    # ── 新增20个数据源（18~37） ──
    ("中国经济网", lambda rl: fetch_ce_news(rate_limiter=rl)),
    ("人民网财经", lambda rl: fetch_people_finance(rate_limiter=rl)),
    ("证券日报", lambda rl: fetch_zqrb_news(rate_limiter=rl)),
    ("上海证券报", lambda rl: fetch_cnstock_news(rate_limiter=rl)),
    ("中国证券报", lambda rl: fetch_cs_news(rate_limiter=rl)),
    ("北京商报", lambda rl: fetch_bbtnews_news(rate_limiter=rl)),
    ("华夏时报", lambda rl: fetch_chinatimes_news(rate_limiter=rl)),
    ("国际金融报", lambda rl: fetch_gfic_news(rate_limiter=rl)),
    ("新京报", lambda rl: fetch_bjnews_news(rate_limiter=rl)),
    ("凤凰财经", lambda rl: fetch_ifeng_finance(rate_limiter=rl)),
    ("搜狐财经", lambda rl: fetch_sohu_business(rate_limiter=rl)),
    ("观察者网", lambda rl: fetch_guancha_news(rate_limiter=rl)),
    ("中国经营报", lambda rl: fetch_cb_news(rate_limiter=rl)),
    ("新华网财经", lambda rl: fetch_xinhua_finance(rate_limiter=rl)),
    ("央视网财经", lambda rl: fetch_cctv_finance(rate_limiter=rl)),
    ("中国网财经", lambda rl: fetch_china_finance(rate_limiter=rl)),
    ("央广网财经", lambda rl: fetch_cnr_finance(rate_limiter=rl)),
    ("南方周末", lambda rl: fetch_infzm_news(rate_limiter=rl)),
    ("参考消息财经", lambda rl: fetch_cankaoxiaoxi_finance(rate_limiter=rl)),
    ("时代财经", lambda rl: fetch_timeweekly_news(rate_limiter=rl)),
]


MAX_WORKERS = 8




def collect_all_news(
    max_pages: int = 3,
    progress_callback: Callable | None = None,
) -> list[dict]:
    """从所有数据源并发采集新闻（内存去重，每次运行全量采集）。
    """
    today = date.today().isoformat()
    print(f"开始大规模采集行业热点 ({today})")
    print(f"数据源: {len(SOURCES)} 个，每源 {max_pages} 页")
    print("=" * 50)

    seen_titles: set[str] = set()
    seen_urls: set[str] = set()
    results: list[tuple[int, dict]] = []
    results_lock = threading.Lock()
    total_so_far = 0
    total_lock = threading.Lock()

    def _run_source(source_name: str, fetch_fn: Callable, idx: int) -> None:
        nonlocal total_so_far
        if progress_callback:
            progress_callback(source_name, "start", 0, max_pages, 0, 0)

        try:
            articles = fetch_fn(_rate_limiter)
            if not articles:
                print(f"  [跳过] {source_name}: 未获取到")
                if progress_callback:
                    progress_callback(source_name, "done", max_pages, max_pages, 0, 0)
                return
        except Exception as e:
            print(f"  [异常] {source_name}: {e}")
            if progress_callback:
                progress_callback(source_name, "error", max_pages, max_pages, 0, 0)
            return

        local_count = 0
        with results_lock:
            for art in articles:
                key = art["title"]
                url_key = art["url"]
                if key not in seen_titles and url_key not in seen_urls:
                    seen_titles.add(key)
                    seen_urls.add(url_key)
                    results.append((idx, art))
                    local_count += 1

        with total_lock:
            total_so_far += local_count
            current_total = total_so_far

        print(f"  [成功] {source_name}: {len(articles)} 条, 去重后 {local_count} 条")
        if progress_callback:
            progress_callback(source_name, "done", max_pages, max_pages, local_count, current_total)

    # 并发执行所有源
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
        futures = {
            executor.submit(_run_source, name, fn, idx): name
            for idx, (name, fn) in enumerate(SOURCES)
        }
        for future in as_completed(futures):
            name = futures[future]
            try:
                future.result()
            except Exception as e:
                print(f"  [线程异常] {name}: {e}")

    # 按源顺序输出
        results.sort(key=lambda x: x[0])
    final_news = [art for _, art in results]

    print(f"\n{'=' * 50}")
    print(f"采集完成: 共获取 {len(final_news)} 条去重新闻 (来自 {len(SOURCES)} 个数据源)")

    return {"news": final_news}
if __name__ == "__main__":
    news = collect_all_news(max_pages=3)["news"]
    for i, item in enumerate(news[:15], 1):
        print(f"{i}. [{item['source']}] {item['title']}")
