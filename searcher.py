"""
searcher.py - 搜索引擎抽象层 + DuckDuckGo 全网搜索实现
提供关键词搜索、结果存储、历史加载功能
"""
import os, json, re, time
from datetime import datetime
from urllib.parse import urlparse


class DuckDuckGoSearchEngine:
    """DuckDuckGo 搜索引擎封装"""

    def __init__(self):
        self._last_search = 0.0
        self._min_interval = 1.5  # 搜索间隔（秒）

    def search(self, keyword, max_results=10, time_range=None, site_filter=None, search_requirement=None):
        """执行搜索，返回 [{title, url, snippet, source}, ...]"""
        elapsed = time.time() - self._last_search
        if elapsed < self._min_interval:
            time.sleep(self._min_interval - elapsed)

        # 追加搜索要求词提升相关性（用户自定义 or 默认意图词）
        if search_requirement:
            query = f"{keyword} {search_requirement}"
        else:
            intent_words = ["市场分析", "行业报告", "市场规模", "行业研究"]
            query = f"{keyword} {' '.join(intent_words[:2])}"
        if site_filter:
            query = f"site:{site_filter} {keyword}"

        from ddgs import DDGS
        results = []
        with DDGS() as ddgs:
            try:
                for r in ddgs.text(query, max_results=max_results):
                    results.append({
                        "title": r.get("title", ""),
                        "url": r.get("href", ""),
                        "snippet": r.get("body", ""),
                        "source": self._extract_source(r.get("href", "")),
                    })
            except Exception:
                # 带意图词失败时降级：用原始关键词
                with DDGS() as ddgs2:
                    for r in ddgs2.text(keyword, max_results=max_results):
                        results.append({
                            "title": r.get("title", ""),
                            "url": r.get("href", ""),
                            "snippet": r.get("body", ""),
                            "source": self._extract_source(r.get("href", "")),
                        })

        self._last_search = time.time()
        return results

    def _extract_source(self, url):
        try:
            netloc = urlparse(url).netloc
            return re.sub(r"^www\.", "", netloc)
        except Exception:
            return ""


# 全局实例
_engine = DuckDuckGoSearchEngine()


# ── 对外统一接口 ──

def search_articles(keyword, max_results=10, time_range=None, site_filter=None, search_requirement=None):
    """搜索文章，返回结果列表"""
    return _engine.search(keyword, max_results, time_range, site_filter, search_requirement)


def save_search_results(keyword, results, output_dir):
    """保存搜索结果到 {output_dir}/search/{date}/search_{keyword}_{ts}.json"""
    date_str = datetime.now().strftime("%Y-%m-%d")
    ts = datetime.now().strftime("%H%M%S")
    safe_kw = re.sub(r'[\\/:*?"<>|]', '_', keyword)[:30]

    search_dir = os.path.join(output_dir, "search", date_str)
    os.makedirs(search_dir, exist_ok=True)

    filepath = os.path.join(search_dir, f"search_{safe_kw}_{ts}.json")
    data = {
        "keyword": keyword,
        "time": datetime.now().isoformat(),
        "results": results,
        "total": len(results),
    }
    with open(filepath, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    return filepath


def load_search_history(output_dir):
    """返回按时间倒序的历史搜索记录列表"""
    search_dir = os.path.join(output_dir, "search")
    if not os.path.isdir(search_dir):
        return []

    history = []
    for date_dir in sorted(os.listdir(search_dir), reverse=True):
        date_path = os.path.join(search_dir, date_dir)
        if not os.path.isdir(date_path):
            continue
        for fname in sorted(os.listdir(date_path), reverse=True):
            if not fname.startswith("search_") or not fname.endswith(".json"):
                continue
            try:
                with open(os.path.join(date_path, fname), "r", encoding="utf-8") as f:
                    data = json.load(f)
                history.append({
                    "keyword": data.get("keyword", ""),
                    "time": data.get("time", ""),
                    "total": data.get("total", 0),
                    "file": os.path.join("search", date_dir, fname).replace("\\", "/"),
                })
            except Exception:
                pass
    return history


def load_search_results(filepath):
    """加载指定搜索结果文件的完整内容"""
    if os.path.exists(filepath):
        with open(filepath, "r", encoding="utf-8") as f:
            return json.load(f)
    return None
