"""
_body_supplement_worker.py - 正文补充采集子进程
扫描已有新闻缓存，对缺少正文的文章执行正文提取并保存回原文件
"""
import sys, os, json
sys.stdout.reconfigure(encoding="utf-8")
sys.stderr.reconfigure(encoding="utf-8")

param_path = sys.argv[1]
with open(param_path, "r", encoding="utf-8") as f:
    params = json.load(f)

output_base = params["output_base"]
max_body_articles = params.get("max_body_articles", 0)
status_file = params["status_file"]

os.chdir(os.path.dirname(os.path.abspath(__file__)))

from datetime import datetime
from collector import enrich_articles_with_bodies

progress_list = []

def log(msg):
    progress_list.append(f"[{datetime.now().strftime('%H:%M:%S')}] {msg}")
    _write_status()

def _write_status(extra=None):
    data = {"progress_list": progress_list[-100:], "body_progress": None, "error": None, "running": True,
            "running_type": "body_supplement"}
    if extra:
        data.update(extra)
    try:
        with open(status_file, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
    except Exception:
        pass

try:
    log("扫描已有文章缓存...")
    all_articles = []
    file_map = {}  # url -> file_path

    if os.path.isdir(output_base):
        for entry in os.listdir(output_base):
            subdir = os.path.join(output_base, entry)
            if not os.path.isdir(subdir) or entry.startswith("."):
                continue
            for fname in os.listdir(subdir):
                if fname.startswith("news_raw_") and fname.endswith(".json"):
                    fpath = os.path.join(subdir, fname)
                    try:
                        with open(fpath, "r", encoding="utf-8") as f:
                            raw_data = json.load(f)
                        for article in raw_data.get("news", []):
                            url = article.get("url", "")
                            if url:
                                all_articles.append(article)
                                file_map[url] = fpath
                    except Exception as e:
                        log(f"读取 {fname} 失败: {e}")

    without_body = [a for a in all_articles if not a.get("body")]
    log(f"缓存总计 {len(all_articles)} 篇，缺少正文 {len(without_body)} 篇")
    _write_status({"total_articles": len(all_articles), "total_without_body": len(without_body)})

    if not without_body:
        log("所有文章已有正文，无需补充采集")
        _write_status({"body_progress": None, "running": False})
        sys.exit(0)

    kw_max = max_body_articles if max_body_articles > 0 else None
    if kw_max:
        without_body = without_body[:kw_max]

    def _on_progress(current, total):
        log(f"正文提取中 ({current}/{total})...")
        _write_status({"body_progress": {"current": current, "total": total}})

    log(f"开始正文补充采集，共 {len(without_body)} 篇...")
    enrich_articles_with_bodies(without_body, max_articles=None, progress_callback=_on_progress)

    # 按文件分组保存
    updated_count = 0
    file_updates = {}
    for art in without_body:
        if art.get("body"):
            url = art.get("url", "")
            fpath = file_map.get(url)
            if fpath:
                file_updates.setdefault(fpath, []).append(art)
                updated_count += 1

    for fpath, articles in file_updates.items():
        try:
            with open(fpath, "r", encoding="utf-8") as f:
                raw_data = json.load(f)
            url_to_article = {a.get("url", ""): a for a in articles}
            for i, art in enumerate(raw_data.get("news", [])):
                url = art.get("url", "")
                if url in url_to_article:
                    raw_data["news"][i]["body"] = url_to_article[url].get("body", "")
            with open(fpath, "w", encoding="utf-8") as f:
                json.dump(raw_data, f, ensure_ascii=False)
        except Exception as e:
            log(f"保存 {os.path.basename(fpath)} 失败: {e}")

    log(f"正文补充采集完成，新增 {updated_count} 篇带正文")
    _write_status({"body_progress": None, "body_count": updated_count, "running": False})

except Exception as e:
    import traceback
    tb = traceback.format_exc()
    log(f"出错: {e}")
    _write_status({"error": str(e), "running": False})
    print(f"BODY WORKER ERROR: {tb}", file=sys.stderr)
    sys.exit(1)
