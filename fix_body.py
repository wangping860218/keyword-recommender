"""
批量补充 news_raw 中的 body 字段（独立脚本）
使用修改后的 extract 逻辑：readability -> trafilatura -> bs4
"""
import sys, os, json, time, re, urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from bs4 import BeautifulSoup as _BS
import readability
import trafilatura
import threading

sys.stdout.reconfigure(encoding="utf-8")

OUTPUT_DIR = r"C:\Users\Admin\Desktop\财经关键词"
RATE_LIMIT = 1.0
WORKERS = 8

class RateLimiter:
    def __init__(self, interval):
        self.interval = interval
        self._last = {}
        self._lock = threading.Lock()
    def wait(self, domain):
        with self._lock:
            elapsed = time.time() - self._last.get(domain, 0.0)
            if elapsed < self.interval:
                time.sleep(self.interval - elapsed)
            self._last[domain] = time.time()

limiter = RateLimiter(RATE_LIMIT)

def _fetch_url(url):
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36",
        "Accept-Language": "zh-CN,zh;q=0.9",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    }
    try:
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=15) as resp:
            return resp.read().decode("utf-8", errors="replace"), None
    except Exception as e:
        return None, str(e)

def _extract_bs4(html):
    try:
        soup = _BS(html, "lxml")
        for tag in soup.find_all(["script", "style", "nav", "header", "footer", "aside"]):
            tag.decompose()
        for sel in ["article", ".article-content", ".article", "#content", ".content",
                    ".post-content", ".main-content", ".news-content", ".detail-content",
                    ".text-content", ".rich_media_content", ".article-body"]:
            el = soup.select_one(sel)
            if el:
                text = el.get_text(separator="\n", strip=True)
                if len(text) > 100:
                    return text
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
        if not html or len(html) < 5000:
            return ""
        try:
            doc = readability.Document(html)
            summ = doc.summary()
            if summ:
                text = _BS(summ, "lxml").get_text(separator="\n", strip=True)
                if len(text) > 100:
                    return text
        except:
            pass
        text = trafilatura.extract(html, include_comments=False, include_tables=False,
                                   no_fallback=False, output_format="txt")
        if text and text.strip() and len(text.strip()) > 100:
            return text.strip()
        text = _extract_bs4(html)
        if text:
            return text
        return ""
    except:
        return ""

def process_article(art):
    url = art.get("url", "")
    if not url or len(url) < 10:
        return art
    if art.get("body", "").strip():
        return art
    body = extract(url)
    if body:
        art["body"] = body
    return art

def process_file(json_path):
    print(f"\n处理: {json_path}")
    with open(json_path, "r", encoding="utf-8") as f:
        data = json.load(f)
    articles = data.get("news", [])
    need_body = [a for a in articles if not a.get("body", "").strip()]
    print(f"  总计 {len(articles)} 篇，需提取 {len(need_body)} 篇")
    if not need_body:
        return 0
    done = 0
    with ThreadPoolExecutor(max_workers=WORKERS) as executor:
        futures = {executor.submit(process_article, a): a for a in need_body}
        for future in as_completed(futures):
            future.result()
            done += 1
            if done % 20 == 0:
                bc = sum(1 for a in articles if a.get("body"))
                print(f"  进度: {done}/{len(need_body)}, 已提取正文 {bc} 篇")
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    body_count = sum(1 for a in articles if a.get("body"))
    print(f"  完成: {body_count}/{len(articles)} 篇有正文")
    return body_count

def main():
    total_with_body = 0
    total_articles = 0
    for date_dir in sorted(os.listdir(OUTPUT_DIR)):
        subdir = os.path.join(OUTPUT_DIR, date_dir)
        if not os.path.isdir(subdir):
            continue
        json_file = os.path.join(subdir, f"news_raw_{date_dir}.json")
        if not os.path.exists(json_file):
            continue
        count = process_file(json_file)
        total_with_body += count
        with open(json_file, "r", encoding="utf-8") as f:
            data = json.load(f)
        total_articles += len(data.get("news", []))
    print(f"\n=== 总计: {total_with_body}/{total_articles} 篇有正文 ===")

if __name__ == "__main__":
    main()
