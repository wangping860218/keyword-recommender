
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
