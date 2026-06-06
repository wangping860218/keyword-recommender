"""
app.py - 行业研究热点关键词工具 Web 界面
运行: python app.py  →  浏览器访问 http://localhost:5000
"""

import sys, os, json, threading, subprocess, tempfile, time
from datetime import datetime
from flask import Flask, render_template, jsonify, request, send_from_directory, send_file

sys.stdout.reconfigure(encoding='utf-8')

from analyzer import (
    add_to_blacklist, remove_from_blacklist, load_blacklist, set_blacklist_output_dir,
    categorize_keywords, generate_topic_suggestions, categorize_keywords_by_chain,
    expand_keyword_chain,
)
from data_extractor import load_rules, save_rules, scan_all_articles, get_rules_config_path, get_cache_path, parse_natural_rules, render_rules_as_text, load_rules_source_text, save_cache, load_processed_urls, collect_all_body_urls
from llm_extractor import LLMExtractor, has_api_key
from searcher import load_search_history, load_search_results

app = Flask(__name__)
app.config["SECRET_KEY"] = os.urandom(16).hex()

task_status = {
    "running": False,
    "progress_list": [],
    "keywords": [],
    "by_sector": {},
    "data_keywords": [],
    "industry_keywords": [],
    "suggestions": [],
    "files": {},
    "output_base": None,
    "news_count": 0,
    "body_count": 0,
    "total_articles": 0,
    "body_progress": None,
    "chain_data": {},
    "keyword_expansion": {},
    "cache_filtered": 0,
    "cache_total": 0,
    "error": None,
    "_paused": False,
}

# 存储上次使用的配置，供定时调度和手动刷新使用
_saved_config = {
    "output_dir": r"C:\Users\Admin\Desktop\财经关键词",
    "top_k": 120,
    "max_pages": 5,
    "collect_time_range": "day",
    "max_body_articles": 0,
}

# 全网搜索任务状态
_search_task = {
    "running": False,
    "stage": "",
    "progress": 0,
    "total": 0,
    "keyword": "",
    "results": [],
    "body_count": 0,
    "log": "",
    "error": None,
    "filepath": None,
}

_search_config = {
    "max_results": 20,
    "time_range": "month",
    "site_filter": "",
    "fetch_body": True,
    "search_requirement": "",
}

SEARCH_STATUS_FILE = os.path.join(tempfile.gettempdir(), "_kw_search_status.json")


# 定时调度配置
_schedule_config = {
    "enabled": True,
    "start_hour": 9,
    "end_hour": 18,
    "interval_hours": 1,
}


def run_pipeline(output_dir: str, top_k: int, max_pages: int = 3, collect_time_range: str = "day", max_body_articles: int = 0, mode: str = "new"):
    """在子进程中执行完整 pipeline，隔离 C 扩展崩溃风险。"""
    global task_status

    # 保留已有数据字段，新采集完成前继续展示，避免页面空白
    old_data = {
        "keywords": task_status.get("keywords", []),
        "by_sector": task_status.get("by_sector", {}),
        "data_keywords": task_status.get("data_keywords", []),
        "industry_keywords": task_status.get("industry_keywords", []),
        "suggestions": task_status.get("suggestions", []),
        "files": task_status.get("files", {}),
        "output_base": task_status.get("output_base"),
        "news_count": task_status.get("news_count", 0),
        "body_count": task_status.get("body_count", 0),
        "total_articles": task_status.get("total_articles", 0),
        "chain_data": task_status.get("chain_data", {}),
        "keyword_expansion": task_status.get("keyword_expansion", {}),
        "cache_filtered": task_status.get("cache_filtered", 0),
        "cache_total": task_status.get("cache_total", 0),
        "source_stats": task_status.get("source_stats", {}),
    }

    task_status = {
        "running": True,
        "progress_list": [],
        "error": None,
        "body_progress": None,
        "_paused": False,
        "max_pages": max_pages,
        "top_k": top_k,
        "collect_time_range": collect_time_range,
        # 保留旧数据，新采集完成前继续展示
        **old_data,
    }

    # 状态文件路径（写入临时目录，worker 和主进程共享）
    STATUS_FILE = os.path.join(tempfile.gettempdir(), "_kw_pipeline_status.json")

    params = {
        "output_dir": output_dir,
        "top_k": top_k,
        "max_pages": max_pages,
        "collect_time_range": collect_time_range,
        "max_body_articles": max_body_articles,
        "mode": mode,
        "status_file": STATUS_FILE,
    }
    param_path = os.path.join(tempfile.gettempdir(), "_kw_pipeline_params.json")
    with open(param_path, "w", encoding="utf-8") as f:
        json.dump(params, f, ensure_ascii=False)

    pipeline_script = os.path.join(os.path.dirname(__file__), "_pipeline_worker.py")
    task_status["_proc"] = subprocess.Popen(
        [sys.executable, pipeline_script, param_path],
        stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )

    def _poll():
        while True:
            try:
                proc = task_status.get("_proc")
                if not proc:
                    break
                ret = proc.poll()
                # 读状态文件
                if os.path.exists(STATUS_FILE):
                    with open(STATUS_FILE, "r", encoding="utf-8") as f:
                        data = json.load(f)
                        if ret == 0:
                            # 成功完成：更新所有数据字段
                            for key in ["progress_list", "keywords", "by_sector", "data_keywords",
                                        "industry_keywords", "suggestions", "files", "news_count",
                                        "body_count", "total_articles", "body_progress",
                                        "chain_data", "keyword_expansion", "cache_filtered",
                                        "cache_total", "source_stats", "error"]:
                                if key in data:
                                    task_status[key] = data[key]
                        elif ret is None:
                            # 运行中：只更新进度，不覆盖已有数据
                            if "progress_list" in data:
                                task_status["progress_list"] = data["progress_list"]
                            if "body_progress" in data:
                                task_status["body_progress"] = data["body_progress"]
                            if "error" in data:
                                task_status["error"] = data["error"]
                        else:
                            # 进程崩溃：尽可能加载已有数据
                            for key in ["progress_list", "keywords", "by_sector", "data_keywords",
                                        "industry_keywords", "suggestions", "files", "news_count",
                                        "body_count", "total_articles", "body_progress",
                                        "chain_data", "keyword_expansion", "cache_filtered",
                                        "cache_total", "source_stats"]:
                                if key in data and data[key]:
                                    task_status[key] = data[key]
                            if "error" in data:
                                task_status["error"] = data["error"]
                if ret is not None:
                    task_status["running"] = False
                    task_status["_proc"] = None
                    if ret != 0 and not task_status.get("error"):
                        stderr = proc.stderr.read().decode("utf-8", errors="replace")[:300] if proc.stderr else ""
                        task_status["error"] = stderr or f"进程异常退出 (code {ret})"
                    break
            except Exception:
                pass
            time.sleep(2)

    threading.Thread(target=_poll, daemon=True).start()


def run_search(keyword, max_results=20, time_range=None, site_filter="", fetch_body=True, search_requirement=""):
    """在子进程中执行全网搜索"""
    global _search_task

    _search_task = {
        "running": True,
        "stage": "starting",
        "progress": 0,
        "total": max_results,
        "keyword": keyword,
        "results": [],
        "body_count": 0,
        "log": "",
        "error": None,
        "filepath": None,
    }

    output_dir = _saved_config.get("output_dir", r"C:\Users\Admin\Desktop\财经关键词")

    params = {
        "keyword": keyword,
        "max_results": max_results,
        "time_range": time_range,
        "site_filter": site_filter or "",
        "search_requirement": search_requirement or "",
        "fetch_body": fetch_body,
        "output_dir": output_dir,
        "status_file": SEARCH_STATUS_FILE,
    }
    param_path = os.path.join(tempfile.gettempdir(), "_kw_search_params.json")
    with open(param_path, "w", encoding="utf-8") as f:
        json.dump(params, f, ensure_ascii=False)

    script = os.path.join(os.path.dirname(__file__), "_search_worker.py")
    _search_task["_proc"] = subprocess.Popen(
        [sys.executable, script, param_path],
        stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )

    def _poll():
        while True:
            try:
                proc = _search_task.get("_proc")
                if not proc:
                    break
                ret = proc.poll()
                if os.path.exists(SEARCH_STATUS_FILE):
                    with open(SEARCH_STATUS_FILE, "r", encoding="utf-8") as f:
                        data = json.load(f)
                    if ret == 0:
                        for key in ["running", "stage", "progress", "total", "keyword",
                                    "results", "body_count", "log", "error", "filepath"]:
                            if key in data:
                                _search_task[key] = data[key]
                    elif ret is None:
                        for key in ["running", "stage", "progress", "total",
                                    "log", "body_count", "keyword", "results"]:
                            if key in data:
                                _search_task[key] = data[key]
                    else:
                        if "log" in data:
                            _search_task["log"] = data["log"]
                        if "error" in data:
                            _search_task["error"] = data["error"]
                if ret is not None:
                    _search_task["running"] = False
                    _search_task["_proc"] = None
                    if ret != 0 and not _search_task.get("error"):
                        stderr = proc.stderr.read().decode("utf-8", errors="replace")[:300] if proc.stderr else ""
                        _search_task["error"] = stderr or f"搜索进程异常退出 (code {ret})"
                    break
            except Exception:
                pass
            time.sleep(1)

    threading.Thread(target=_poll, daemon=True).start()


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/cache/stats")
def cache_stats():
    """扫描所有 news_raw 文件（URL去重），返回已采集文章总量和正文提取统计（与 pipeline 数据来源一致）。"""
    output_dir = request.args.get("output_dir", r"C:\Users\Admin\Desktop\财经关键词")
    seen_urls = set()
    total = 0
    body_count = 0

    if os.path.isdir(output_dir):
        for entry in os.listdir(output_dir):
            subdir = os.path.join(output_dir, entry)
            if not os.path.isdir(subdir) or entry.startswith("."):
                continue
            for fname in os.listdir(subdir):
                if fname.startswith("news_raw_") and fname.endswith(".json"):
                    try:
                        with open(os.path.join(subdir, fname), "r", encoding="utf-8") as f:
                            raw_data = json.load(f)
                        for article in raw_data.get("news", []):
                            url = article.get("url", "")
                            if url and url not in seen_urls:
                                seen_urls.add(url)
                                total += 1
                                if article.get("body"):
                                    body_count += 1
                    except:
                        pass

    return jsonify({"total": total, "body_count": body_count})


@app.route("/api/start", methods=["POST"])
def start():
    global task_status
    if task_status["running"]:
        return jsonify({"status": "error", "message": "任务正在运行中"})

    data = request.get_json() or {}
    top_k = int(data.get("top_k", 40))
    output_dir = data.get("output_dir", r"C:\Users\Admin\Desktop\财经关键词")
    max_pages = int(data.get("max_pages", 3))
    collect_time_range = data.get("collect_time_range", "day")
    max_body_articles = int(data.get("max_body_articles", 0))
    mode = data.get("mode", "new")

    # 保存配置供定时调度和手动刷新使用
    global _saved_config
    _saved_config.update({
        "output_dir": output_dir,
        "top_k": top_k,
        "max_pages": max_pages,
        "collect_time_range": collect_time_range,
        "max_body_articles": max_body_articles,
    })

    run_pipeline(output_dir, top_k, max_pages, collect_time_range, max_body_articles, mode)
    return jsonify({"status": "ok"})


@app.route("/api/refresh", methods=["POST"])
def refresh():
    """手动触发采集，接受可选配置参数，否则使用已保存的配置。"""
    global task_status
    if task_status["running"]:
        return jsonify({"status": "error", "message": "任务正在运行中"})

    data = request.get_json() or {}
    if data:
        top_k = int(data.get("top_k", _saved_config["top_k"]))
        output_dir = data.get("output_dir", _saved_config["output_dir"])
        max_pages = int(data.get("max_pages", _saved_config["max_pages"]))
        collect_time_range = data.get("collect_time_range", _saved_config["collect_time_range"])
        max_body_articles = int(data.get("max_body_articles", _saved_config["max_body_articles"]))
        _saved_config.update({
            "top_k": top_k, "output_dir": output_dir,
            "max_pages": max_pages, "collect_time_range": collect_time_range,
            "max_body_articles": max_body_articles,
        })
    else:
        top_k = _saved_config["top_k"]
        output_dir = _saved_config["output_dir"]
        max_pages = _saved_config["max_pages"]
        collect_time_range = _saved_config["collect_time_range"]
        max_body_articles = _saved_config["max_body_articles"]

    run_pipeline(output_dir, top_k, max_pages, collect_time_range, max_body_articles, "new")
    return jsonify({"status": "ok"})


@app.route("/api/supplement-bodies", methods=["POST"])
def supplement_bodies():
    """正文补充采集：扫描已有缓存，对缺少正文的文章执行正文提取。"""
    global task_status
    if task_status["running"]:
        return jsonify({"status": "error", "message": "任务正在运行中"})

    data = request.get_json() or {}
    output_dir = data.get("output_dir", _saved_config["output_dir"])
    max_body_articles = int(data.get("max_body_articles", 0))

    # 扫描时用 output_dir 根目录（worker 会遍历其中的日期子目录查找 news_raw 文件）
    output_base = output_dir

    # 重置任务状态
    task_status = {
        "running": True,
        "progress_list": [],
        "keywords": [],
        "by_sector": {},
        "data_keywords": [],
        "industry_keywords": [],
        "suggestions": [],
        "files": {},
        "output_base": None,
        "news_count": 0,
        "body_count": 0,
        "total_articles": 0,
        "body_progress": None,
        "chain_data": {},
        "keyword_expansion": {},
        "cache_filtered": 0,
        "cache_total": 0,
        "error": None,
        "_paused": False,
        "source_stats": {},
    }

    STATUS_FILE = os.path.join(tempfile.gettempdir(), "_kw_pipeline_status.json")
    params = {
        "output_base": output_base,
        "max_body_articles": max_body_articles,
        "status_file": STATUS_FILE,
    }
    param_path = os.path.join(tempfile.gettempdir(), "_body_supplement_params.json")
    with open(param_path, "w", encoding="utf-8") as f:
        json.dump(params, f, ensure_ascii=False)

    worker_script = os.path.join(os.path.dirname(__file__), "_body_supplement_worker.py")
    task_status["_proc"] = subprocess.Popen(
        [sys.executable, worker_script, param_path],
        stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )

    def _poll():
        while True:
            try:
                proc = task_status.get("_proc")
                if not proc:
                    break
                ret = proc.poll()
                if os.path.exists(STATUS_FILE):
                    with open(STATUS_FILE, "r", encoding="utf-8") as f:
                        data = json.load(f)
                        if ret == 0:
                            for key in ["progress_list", "body_progress", "body_count", "error",
                                         "running_type", "total_articles", "total_without_body"]:
                                if key in data:
                                    task_status[key] = data[key]
                        elif ret is None:
                            if "progress_list" in data:
                                task_status["progress_list"] = data["progress_list"]
                            if "body_progress" in data:
                                task_status["body_progress"] = data["body_progress"]
                            if "error" in data:
                                task_status["error"] = data["error"]
                        else:
                            if "progress_list" in data:
                                task_status["progress_list"] = data["progress_list"]
                            if "error" in data:
                                task_status["error"] = data["error"]
                if ret is not None:
                    task_status["running"] = False
                    task_status["_proc"] = None
                    if ret != 0 and not task_status.get("error"):
                        stderr = proc.stderr.read().decode("utf-8", errors="replace")[:300] if proc.stderr else ""
                        task_status["error"] = stderr or f"进程异常退出 (code {ret})"
                    break
            except Exception:
                pass
            time.sleep(2)

    threading.Thread(target=_poll, daemon=True).start()
    return jsonify({"status": "ok"})


@app.route("/api/schedule/config", methods=["GET", "POST"])
def schedule_config():
    """获取或设置定时调度配置。"""
    if request.method == "POST":
        data = request.get_json() or {}
        if "enabled" in data:
            _schedule_config["enabled"] = bool(data["enabled"])
        if "start_hour" in data:
            _schedule_config["start_hour"] = int(data["start_hour"])
        if "end_hour" in data:
            _schedule_config["end_hour"] = int(data["end_hour"])
        if "interval_hours" in data:
            _schedule_config["interval_hours"] = float(data["interval_hours"])
        return jsonify({"status": "ok", "config": _schedule_config})
    return jsonify(_schedule_config)


@app.route("/api/content/config", methods=["POST"])
def save_content_config():
    """保存内容采集参数（数量、采集页数等）。"""
    data = request.get_json() or {}
    global _saved_config
    if "top_k" in data:
        _saved_config["top_k"] = int(data["top_k"])
    if "max_pages" in data:
        _saved_config["max_pages"] = int(data["max_pages"])
    if "collect_time_range" in data:
        _saved_config["collect_time_range"] = data["collect_time_range"]
    if "max_body_articles" in data:
        _saved_config["max_body_articles"] = int(data["max_body_articles"])
    if "output_dir" in data:
        _saved_config["output_dir"] = data["output_dir"]
    return jsonify({"status": "ok", "config": _saved_config})


def _ensure_status_from_disk():
    """如果 task_status 数据为空，从最新的 keywords_*.json 文件恢复"""
    global task_status
    if task_status.get("keywords") and task_status["news_count"] > 0:
        return  # 内存已有数据
    if task_status.get("running"):
        return  # 正在运行，不需要加载
    output_base = _saved_config.get("output_dir", r"C:\Users\Admin\Desktop\财经关键词")
    if not os.path.isdir(output_base):
        return
    # 找最新的日期目录
    date_dirs = sorted([d for d in os.listdir(output_base)
                        if os.path.isdir(os.path.join(output_base, d)) and d[0].isdigit()],
                       reverse=True)
    for date_dir in date_dirs:
        kw_file = os.path.join(output_base, date_dir, f"keywords_{date_dir}.json")
        if not os.path.exists(kw_file):
            continue
        try:
            with open(kw_file, "r", encoding="utf-8") as f:
                data = json.load(f)
            task_status["keywords"] = data.get("keywords", [])
            task_status["by_sector"] = data.get("by_sector", {})
            task_status["data_keywords"] = data.get("data_keywords", [])
            task_status["industry_keywords"] = data.get("industry_keywords", [])
            task_status["suggestions"] = data.get("topic_suggestions", [])[:8]
            task_status["chain_data"] = data.get("chain_data", {})
            task_status["keyword_expansion"] = data.get("keyword_expansion", {})
            task_status["news_count"] = data.get("total_keywords", 0) * 4  # 估算
            task_status["files"] = {
                "json": f"{date_dir}/keywords_{date_dir}.json",
                "txt": f"{date_dir}/keywords_{date_dir}.txt",
                "csv": f"{date_dir}/keywords_{date_dir}.csv",
                "sector": f"{date_dir}/sector_{date_dir}.txt",
                "topics": f"{date_dir}/topics_{date_dir}.txt",
            }
            # 尝试从 news_raw 获取真实文章数和正文数
            raw_file = os.path.join(output_base, date_dir, f"news_raw_{date_dir}.json")
            if os.path.exists(raw_file):
                try:
                    with open(raw_file, "r", encoding="utf-8") as f:
                        raw = json.load(f)
                    news_list = raw.get("news", [])
                    task_status["news_count"] = len(news_list)
                    task_status["body_count"] = sum(1 for a in news_list if a.get("body"))
                    task_status["total_articles"] = len(news_list)
                except Exception:
                    pass
            return
        except Exception:
            continue


@app.route("/api/status")
def status():
    global task_status
    _ensure_status_from_disk()
    # 过滤黑名单词
    blacklist = load_blacklist()
    raw_kws = task_status["keywords"] if task_status["keywords"] else []
    top_k = task_status.get("top_k", _saved_config.get("top_k", 30))
    if blacklist:
        filtered_kws = []
        for kw in raw_kws:
            if kw["word"] not in blacklist:
                filtered_kws.append(kw)
                if len(filtered_kws) >= top_k:
                    break
    else:
        filtered_kws = raw_kws[:top_k]
    # 过滤 keyword_expansion 中的黑名单词
    raw_expansion = task_status.get("keyword_expansion", {})
    if blacklist and raw_expansion:
        filtered_expansion = {}
        for kw, positions in raw_expansion.items():
            if kw in blacklist:
                continue
            filtered_positions = {}
            for pos_name, terms in positions.items():
                filtered_terms = [t for t in terms if t not in blacklist]
                if filtered_terms:
                    filtered_positions[pos_name] = filtered_terms
            if filtered_positions:
                filtered_expansion[kw] = filtered_positions
    else:
        filtered_expansion = raw_expansion
    return jsonify({
        "running": task_status["running"],
        "progress": "\n".join(task_status["progress_list"][-25:]),
        "progress_list": task_status["progress_list"],
        "keywords": filtered_kws,
        "by_sector": task_status["by_sector"],
        "data_keywords": task_status["data_keywords"],
        "industry_keywords": task_status["industry_keywords"],
        "suggestions": task_status["suggestions"][:8],
        "files": task_status["files"],
        "news_count": task_status["news_count"],
        "body_count": task_status.get("body_count", 0),
        "total_articles": task_status.get("total_articles", 0),
        "body_progress": task_status.get("body_progress"),
        "chain_data": task_status.get("chain_data", {}),
        "keyword_expansion": filtered_expansion,
        "cache_filtered": task_status.get("cache_filtered", 0),
        "cache_total": task_status.get("cache_total", 0),
        "source_stats": task_status.get("source_stats", {}),
        "error": task_status["error"],
        "paused": task_status.get("_paused", False),
    })


@app.route("/api/articles/list", methods=["GET"])
def articles_list():
    """获取采集文章列表（仅显示有正文的文章）"""
    page = int(request.args.get("page", 1))
    page_size = int(request.args.get("page_size", 20))
    search_keyword = request.args.get("keyword", "").strip()

    _ensure_status_from_disk()
    articles = []
    industry_keywords = []

    # 使用与 _ensure_status_from_disk 相同的 output_base 路径
    output_base = _saved_config.get("output_dir", r"C:\Users\Admin\Desktop\财经关键词")
    if os.path.isdir(output_base):
        dirs = sorted([d for d in os.listdir(output_base) if os.path.isdir(os.path.join(output_base, d)) and d[0].isdigit()], reverse=True)
        for date_dir in dirs:
            raw_file = os.path.join(output_base, date_dir, f"news_raw_{date_dir}.json")
            kw_file = os.path.join(output_base, date_dir, f"keywords_{date_dir}.json")
            if os.path.exists(raw_file):
                try:
                    with open(raw_file, "r", encoding="utf-8") as f:
                        raw = json.load(f)
                    articles = raw.get("news", [])
                    # 加载行业关键词库
                    if os.path.exists(kw_file):
                        try:
                            with open(kw_file, "r", encoding="utf-8") as f:
                                kw_data = json.load(f)
                            industry_keywords = [kw["word"] for kw in kw_data.get("keywords", [])]
                        except Exception:
                            pass
                    break
                except Exception:
                    pass

    # 只保留有正文且匹配到行业关键词的文章，过滤黑名单
    blacklist = load_blacklist()
    def extract_keywords(title, body, industry_kws):
        """从行业关键词库中提取文章涉及的核心关键词（排除黑名单）"""
        text = (title or "") + " " + (body or "")
        matched = []
        for kw in industry_kws:
            if kw in text and kw not in blacklist:
                matched.append(kw)
                if len(matched) >= 3:
                    break
        return matched

    articles = [a for a in articles if a.get("body") and extract_keywords(a.get("title", ""), a.get("body", ""), industry_keywords)]

    # 过滤
    if search_keyword:
        articles = [a for a in articles if search_keyword.lower() in a.get("title", "").lower()]

    total = len(articles)

    # 分页
    start = (page - 1) * page_size
    end = start + page_size
    page_articles = articles[start:end]

    def analyze_sentiment(body):
        """简单分析正文情感，判断利多/利空"""
        if not body:
            return "neutral", "中性"
        body_lower = body.lower()
        # 利多关键词
        bullish_words = ["涨", "增长", "利好", "盈利", "突破", "创新高", "扩张", "增长", "提升", "强劲", "超预期", "首涨", "大涨", "收涨", "上升", "加码", "看好", "布局", "爆发", "景气", "加速", "订单", "签约", "中标"]
        # 利空关键词
        bearish_words = ["跌", "下降", "利空", "亏损", "裁员", "收缩", "降价", "预警", "下调", "放缓", "危机", "违约", "破产", "处罚", "整改", "调查", "退市", "暴跌", "收跌", "下滑", "减持", "风险", "不确定"]
        bullish_count = sum(1 for w in bullish_words if w in body_lower)
        bearish_count = sum(1 for w in bearish_words if w in body_lower)
        if bullish_count > bearish_count:
            return "bullish", "利多"
        elif bearish_count > bullish_count:
            return "bearish", "利空"
        return "neutral", "中性"

    def _extract_article_time(time_field, body):
        """从time字段或body中提取文章发布时间"""
        import re
        # 1. 如果time是Unix时间戳，转换
        if time_field and time_field.isdigit() and len(time_field) == 10:
            import datetime
            try:
                ts = int(time_field)
                dt = datetime.datetime.fromtimestamp(ts)
                return dt.strftime("%Y-%m-%d")
            except:
                pass
        # 2. 从body开头提取日期格式
        if body:
            # 匹配 "6月5日"、"2026年6月5日" 等格式
            import re
            patterns = [
                r'(\d{4})年(\d{1,2})月(\d{1,2})日',        # 2026年6月5日
                r'^(?:来源[：:]\S+[^\d\n]*)?(\d{1,2})月(\d{1,2})日',  # 来源：界面 6月1日 或 直接6月1日
            ]
            for pat in patterns:
                m = re.search(pat, body[:100], re.MULTILINE)
                if m:
                    groups = m.groups()
                    if len(groups) == 3:
                        y, mo, d = groups
                        return f"{y}-{mo.zfill(2)}-{d.zfill(2)}"
                    elif len(groups) == 2:
                        mo, d = groups
                        return f"2026-{mo.zfill(2)}-{d.zfill(2)}"
        return "未知"

    def clean_body(body):
        """清理正文中的网站导航/分类标签"""
        if not body:
            return ""
        # 这些导航标签需要过滤
        nav_tags = ["首页", "科技", "金融", "证券", "地产", "汽车", "健康", "地方", "硬科技", "文旅", "数据", "ESG", "双碳", "电厂", "商业", "消费", "工业", "时尚", "交通", "医药", "互联网", "创投", "能源", "数码", "教育", "食品", "新能源", "家电", "酒业", "物流", "零售", "美妆", "体育", "楼市", "家居", "餐饮", "日用", "企服", "珠宝", "腕表", "智库", "农业", "出海", "财经", "投资", "IPO", "宏观", "股市", "财富", "有连云", "新闻", "天下", "中国", "评论", "职场", "国是", "文娱", "影像", "营销", "大湾区", "长三角", "中西部", "文化生活", "生活方式", "美食美酒", "艺术", "游戏", "正午", "箭厂", "VIP", "投资早晚报", "宏观晚6点", "打新早报", "盘前机会前瞻", "盘中必读", "风口价值"]
        for tag in nav_tags:
            body = body.replace(tag, "")
        return body

    def extract_keywords(title, body, industry_kws):
        """从行业关键词库中提取文章涉及的核心关键词"""
        text = (title or "") + " " + (body or "")
        matched = []
        for kw in industry_kws:
            if kw in text:
                matched.append(kw)
                if len(matched) >= 3:
                    break
        return matched

    return jsonify({
        "status": "ok",
        "total": total,
        "page": page,
        "page_size": page_size,
        "articles": [
            {
                "title": a.get("title", ""),
                "snippet": clean_body(a.get("body", ""))[:300] if a.get("body") else "",
                "source": a.get("source", ""),
                "url": a.get("url", ""),
                "publish_time": _extract_article_time(a.get("time", ""), a.get("body", "") or ""),
                "sentiment": analyze_sentiment(clean_body(a.get("body", "")))[0],
                "sentiment_label": analyze_sentiment(clean_body(a.get("body", "")))[1],
                "keywords": extract_keywords(a.get("title", ""), clean_body(a.get("body", "")), industry_keywords),
            }
            for a in page_articles
        ]
    })


# ── 关键词市场分析文章搜集 ──


@app.route("/api/market-search/start", methods=["POST"])
def search_start():
    """启动全网搜索"""
    global _search_task
    if _search_task.get("running"):
        return jsonify({"status": "error", "message": "已有搜索任务正在运行"}), 400

    data = request.get_json() or {}
    keyword = (data.get("keyword") or "").strip()
    if not keyword:
        return jsonify({"status": "error", "message": "请输入关键词"}), 400

    max_results = int(data.get("max_results", _search_config["max_results"]))
    time_range = data.get("time_range", _search_config.get("time_range"))
    site_filter = data.get("site_filter", _search_config.get("site_filter", ""))
    fetch_body = data.get("fetch_body", _search_config.get("fetch_body", True))
    search_requirement = data.get("search_requirement", _search_config.get("search_requirement", ""))

    # 更新配置
    _search_config.update({
        "max_results": max_results,
        "time_range": time_range,
        "site_filter": site_filter,
        "fetch_body": fetch_body,
        "search_requirement": search_requirement,
    })

    run_search(keyword, max_results, time_range, site_filter, fetch_body, search_requirement)
    return jsonify({"status": "ok", "keyword": keyword})


@app.route("/api/market-search/status")
def search_status():
    """获取搜索任务状态和结果"""
    task = _search_task
    return jsonify({
        "running": task.get("running", False),
        "stage": task.get("stage", ""),
        "progress": task.get("progress", 0),
        "total": task.get("total", 0),
        "keyword": task.get("keyword", ""),
        "results": task.get("results", []),
        "body_count": task.get("body_count", 0),
        "log": task.get("log", ""),
        "error": task.get("error"),
    })


@app.route("/api/market-search/stop", methods=["POST"])
def search_stop():
    """取消搜索任务"""
    global _search_task
    proc = _search_task.get("_proc")
    if proc:
        try:
            proc.terminate()
        except Exception:
            pass
        try:
            proc.kill()
        except Exception:
            pass
    _search_task["running"] = False
    _search_task["_proc"] = None
    _search_task["log"] = "⛔ 搜索已取消"
    return jsonify({"status": "ok"})


@app.route("/api/market-search/config", methods=["GET", "POST"])
def search_config():
    """获取或设置搜索规则配置"""
    if request.method == "POST":
        data = request.get_json() or {}
        if "max_results" in data:
            _search_config["max_results"] = int(data["max_results"])
        if "time_range" in data:
            _search_config["time_range"] = data["time_range"] or None
        if "site_filter" in data:
            _search_config["site_filter"] = data.get("site_filter", "")
        if "fetch_body" in data:
            _search_config["fetch_body"] = bool(data["fetch_body"])
        if "search_requirement" in data:
            _search_config["search_requirement"] = data.get("search_requirement", "")
        return jsonify({"status": "ok", "config": _search_config})
    return jsonify(_search_config)


@app.route("/api/market-search/history")
def search_history():
    """获取历史搜索记录"""
    output_dir = _saved_config.get("output_dir", r"C:\Users\Admin\Desktop\财经关键词")
    history = load_search_history(output_dir)
    return jsonify({"history": history})


# ── 统计数据看板 ──


@app.route("/api/stats/extract", methods=["POST"])
def stats_extract():
    """扫描所有 news_raw 文件，从正文中抽取统计数据。"""
    data = request.get_json() or {}
    output_base = data.get("output_dir") or _saved_config.get("output_dir") or r"C:\Users\Admin\Desktop\财经关键词"
    mode = data.get("mode", "full")

    rules_path = get_rules_config_path(output_base)
    rules = load_rules(rules_path)
    cache_path = get_cache_path(output_base)

    if mode == "incremental":
        # 增量模式：只处理新增文章
        existing_urls = load_processed_urls(cache_path)
        total_processed = len(existing_urls)
        result = scan_all_articles(output_base, rules, existing_urls=existing_urls)
        all_urls = existing_urls | set(result.get("new_urls", []))
        save_cache(cache_path, result, all_urls)
        result["new_count"] = len(result.get("new_urls", []))
        result["total_processed"] = len(all_urls)
        if "new_urls" in result:
            del result["new_urls"]
        return jsonify(result)

    # 全量模式
    result = scan_all_articles(output_base, rules)
    all_urls = collect_all_body_urls(output_base)
    save_cache(cache_path, result, all_urls)
    return jsonify(result)


@app.route("/api/stats/data")
def stats_data():
    """返回缓存的统计数据。"""
    output_base = _saved_config.get("output_dir") or r"C:\Users\Admin\Desktop\财经关键词"
    cache_path = get_cache_path(output_base)
    if os.path.exists(cache_path):
        try:
            with open(cache_path, "r", encoding="utf-8") as f:
                return jsonify(json.load(f))
        except Exception:
            pass
    return jsonify({"total": 0, "article_count": 0, "source_count": 0, "by_type": {}, "updated_at": ""})


@app.route("/api/stats/rules", methods=["GET", "POST"])
def stats_rules():
    """获取或保存规则配置。"""
    output_dir = _saved_config.get("output_dir", r"C:\Users\Admin\Desktop\财经关键词")
    rules_path = get_rules_config_path(output_dir)

    if request.method == "POST":
        data = request.get_json() or {}
        # 支持自然语言文本格式（rules_text字段）
        text_rules = data.get("rules_text")
        if text_rules:
            rules = parse_natural_rules(text_rules)
            save_rules(rules_path, rules, source_text=text_rules)
        else:
            rules = data.get("rules", [])
            if rules:
                save_rules(rules_path, rules)
        if not rules:
            return jsonify({"status": "error", "message": "规则不能为空"}), 400
        return jsonify({"status": "ok", "count": len(rules)})

    rules = load_rules(rules_path)
    fmt = request.args.get("format", "json")
    if fmt == "text":
        # 优先返回保存时的原始文本
        source = load_rules_source_text(rules_path)
        if source:
            return jsonify({"text": source})
        return jsonify({"text": render_rules_as_text(rules)})
    return jsonify({"rules": rules})


@app.route("/api/stats/rules/reset", methods=["POST"])
def stats_rules_reset():
    """重置规则为默认。"""
    from data_extractor import DEFAULT_RULES, save_rules
    output_dir = _saved_config.get("output_dir", r"C:\Users\Admin\Desktop\财经关键词")
    rules_path = get_rules_config_path(output_dir)
    save_rules(rules_path, DEFAULT_RULES, source_text="")
    return jsonify({"rules": DEFAULT_RULES})


# ── LLM 智能提取 ──

_llm_status = {
    "running": False,
    "progress": 0,
    "total": 0,
    "current_title": "",
    "status": "",
    "error": None,
}


@app.route("/api/stats/extract/llm", methods=["POST"])
def stats_extract_llm():
    """启动 LLM 智能数据提取（后台执行）。"""
    global _llm_status
    if _llm_status["running"]:
        return jsonify({"status": "error", "message": "已有提取任务正在运行"}), 400
    if not has_api_key():
        return jsonify({"status": "error", "message": "未配置 API key"}), 400

    output_base = _saved_config.get("output_dir", r"C:\Users\Admin\Desktop\财经关键词")
    if not os.path.isdir(output_base):
        return jsonify({"status": "error", "message": "数据目录不存在"}), 400

    # 收集所有有正文的文章
    articles = []
    for entry in sorted(os.listdir(output_base)):
        subdir = os.path.join(output_base, entry)
        if not os.path.isdir(subdir) or entry.startswith("."):
            continue
        for fname in sorted(os.listdir(subdir)):
            if not fname.startswith("news_raw_") or not fname.endswith(".json"):
                continue
            try:
                with open(os.path.join(subdir, fname), "r", encoding="utf-8") as f:
                    raw_data = json.load(f)
            except Exception:
                continue
            for article in raw_data.get("news", []):
                if article.get("url") and article.get("body"):
                    articles.append(article)

    if not articles:
        return jsonify({"status": "error", "message": "没有有正文的文章"}), 400

    # 重置状态
    _llm_status = {
        "running": True,
        "progress": 0,
        "total": len(articles),
        "current_title": "",
        "status": "准备中...",
        "error": None,
    }

    # 启动后台线程
    import threading
    t = threading.Thread(target=_run_llm_extraction, args=(articles, output_base), daemon=True)
    t.start()

    return jsonify({"status": "ok", "total": len(articles)})


@app.route("/api/stats/extract/llm/status")
def stats_llm_status():
    """获取 LLM 提取进度。"""
    return jsonify(_llm_status)


def _run_llm_extraction(articles: list, output_base: str):
    """后台执行 LLM 提取。"""
    global _llm_status
    try:
        ext = LLMExtractor()
        seen_urls = set()
        all_articles_for_extract = []

        for a in articles:
            url = a.get("url", "")
            if url and url not in seen_urls:
                seen_urls.add(url)
                all_articles_for_extract.append(a)

        total = len(all_articles_for_extract)
        _llm_status["total"] = total

        def progress_cb(current, total, title, status_text):
            _llm_status["progress"] = current
            _llm_status["total"] = total
            _llm_status["current_title"] = title or ""
            _llm_status["status"] = status_text

        result = ext.extract_all(all_articles_for_extract,
                                 max_workers=5, delay=0,
                                 progress_callback=progress_cb)

        # 结果写入缓存
        cache_path = get_cache_path(output_base)
        all_urls = set()
        for a in articles:
            if a.get("url") and a.get("body"):
                all_urls.add(a["url"])
        save_cache(cache_path, result, all_urls)

        # 写入 stats_rules.json 标记为 LLM 结果
        rules_path = get_rules_config_path(output_base)
        try:
            with open(rules_path, "r", encoding="utf-8") as f:
                rules_data = json.load(f)
        except Exception:
            rules_data = {}
        rules_data["last_llm_result"] = result.get("total", 0)
        try:
            with open(rules_path, "w", encoding="utf-8") as f:
                json.dump(rules_data, f, ensure_ascii=False, indent=2)
        except Exception:
            pass

        _llm_status["running"] = False
        _llm_status["status"] = "完成"
        _llm_status["result"] = {
            "total": result.get("total", 0),
            "article_count": result.get("article_count", 0),
            "source_count": result.get("source_count", 0),
        }
    except Exception as e:
        _llm_status["running"] = False
        _llm_status["status"] = "失败"
        _llm_status["error"] = str(e)
        import traceback
        traceback.print_exc()


@app.route("/api/stop", methods=["POST"])
def stop_pipeline():
    """取消采集：终止正在运行的子进程。"""
    global task_status
    proc = task_status.get("_proc")
    if proc:
        try:
            proc.terminate()
        except Exception:
            pass
        try:
            proc.kill()
        except Exception:
            pass
    task_status["running"] = False
    task_status["_proc"] = None
    task_status["_paused"] = False
    task_status["progress_list"].append("⛔ 采集已被用户取消")
    return jsonify({"status": "ok", "message": "已取消采集"})


@app.route("/api/pause", methods=["POST"])
def pause_pipeline():
    """暂停/继续采集：切换子进程的挂起状态。"""
    global task_status
    proc = task_status.get("_proc")
    if not proc:
        return jsonify({"status": "error", "message": "没有运行中的任务"})

    pid = proc.pid
    if not pid:
        return jsonify({"status": "error", "message": "无法获取进程ID"})

    import subprocess
    currently_paused = task_status.get("_paused", False)

    if currently_paused:
        # 恢复
        try:
            subprocess.run(["wmic", "process", f"where", f"processid={pid}", "call", "resume"],
                           capture_output=True, timeout=5)
        except Exception:
            pass
        task_status["_paused"] = False
        task_status["progress_list"].append("▶ 采集已继续")
        return jsonify({"status": "ok", "message": "已继续采集", "paused": False})
    else:
        # 暂停
        try:
            subprocess.run(["wmic", "process", f"where", f"processid={pid}", "call", "suspend"],
                           capture_output=True, timeout=5)
        except Exception:
            pass
        task_status["_paused"] = True
        task_status["progress_list"].append("⏸ 采集已暂停")
        return jsonify({"status": "ok", "message": "已暂停采集", "paused": True})


@app.route("/api/filter")
def filter_keywords():
    """按时间范围筛选关键词，支持排除近期已出现词。"""
    time_range = request.args.get("time_range", "day")
    exclude_last = int(request.args.get("exclude_last", "0"))
    top_k = int(request.args.get("top_k", 30))

    output_base = task_status.get("output_base")
    if not output_base:
        return jsonify({"keywords": [], "by_sector": {}, "suggestions": [], "message": "请先采集数据"})

    history_dir = os.path.join(output_base, "history")

    # 筛选关键词
    filtered = filter_keywords_by_time(history_dir, time_range, exclude_last)
    if not filtered:
        return jsonify({"keywords": [], "by_sector": {}, "suggestions": [], "message": "筛选范围内无数据"})

    # 过滤黑名单词
    blacklist = load_blacklist()
    if blacklist:
        filtered = [kw for kw in filtered if kw["word"] not in blacklist]

    # 重新计算行业赛道和选题建议
    cats = categorize_keywords(filtered[:top_k])
    suggestions = generate_topic_suggestions(filtered)
    by_sector = {
        k: [kw["word"] for kw in v[:6]]
        for k, v in cats["by_sector"].items() if v
    }

    return jsonify({
        "keywords": filtered[:top_k],
        "by_sector": by_sector,
        "chain_data": categorize_keywords_by_chain(filtered[:top_k]),
        "keyword_expansion": expand_keyword_chain(filtered[:top_k]),
        "data_keywords": [kw["word"] for kw in cats.get("data_keywords", [])[:8]],
        "industry_keywords": [kw["word"] for kw in cats.get("industry_keywords", [])[:8]],
        "suggestions": suggestions[:8],
        "time_range": time_range,
        "exclude_last": exclude_last,
    })


# ── 黑名单管理 ──


def _sync_blacklist_dir():
    """将黑名单目录设为当前 output_base（如有）。"""
    base = task_status.get("output_base")
    if base:
        set_blacklist_output_dir(base)


@app.route("/api/blacklist/add", methods=["POST"])
def blacklist_add():
    _sync_blacklist_dir()
    data = request.get_json() or {}
    word = data.get("word", "").strip()
    if not word:
        return jsonify({"status": "error", "message": "缺少关键词"})
    added = add_to_blacklist(word)
    return jsonify({"status": "ok" if added else "exists", "word": word})


@app.route("/api/blacklist/remove", methods=["POST"])
def blacklist_remove():
    _sync_blacklist_dir()
    data = request.get_json() or {}
    word = data.get("word", "").strip()
    if not word:
        return jsonify({"status": "error", "message": "缺少关键词"})
    removed = remove_from_blacklist(word)
    return jsonify({"status": "ok" if removed else "not_found", "word": word})


@app.route("/api/blacklist/list")
def blacklist_list():
    _sync_blacklist_dir()
    words = load_blacklist()
    return jsonify({"words": sorted(words), "total": len(words)})


@app.route("/api/blacklist/download")
def blacklist_download():
    """下载黑名单JSON文件。"""
    from analyzer import _get_blacklist_path
    path = _get_blacklist_path()
    if os.path.exists(path):
        return send_file(path, as_attachment=True, download_name="keyword_blacklist.json")
    return jsonify({"status": "error", "message": "黑名单文件不存在"}), 404


@app.route("/api/download/<path:filename>")
def download(filename):
    # 优先使用配置的实际输出目录
    base = task_status.get("output_base")
    if not base or base == "":
        base = _saved_config.get("output_dir", r"C:\Users\Admin\Desktop\财经关键词")
    if not base or not os.path.isdir(base):
        base = os.getcwd()
    return send_from_directory(base, filename, as_attachment=True)


# ── 启动时从磁盘加载最新结果 ──


def load_latest_results():
    """从磁盘加载最新保存的结果到 task_status，支持服务器重启后恢复显示。"""
    global task_status
    output_dir = _saved_config.get("output_dir", r"C:\Users\Admin\Desktop\财经关键词")
    if not os.path.isdir(output_dir):
        return

    # 找到最新日期子目录
    date_dirs = []
    for entry in os.listdir(output_dir):
        subdir = os.path.join(output_dir, entry)
        if os.path.isdir(subdir) and len(entry) == 10 and entry[4] == "-" and entry[7] == "-":
            date_dirs.append(entry)
    if not date_dirs:
        return
    latest_date = max(date_dirs)
    latest_dir = os.path.join(output_dir, latest_date)

    # 读取 keywords JSON
    kw_path = os.path.join(latest_dir, f"keywords_{latest_date}.json")
    if not os.path.exists(kw_path):
        return

    try:
        with open(kw_path, "r", encoding="utf-8") as f:
            data = json.load(f)

        # 计算各文件相对路径
        def _rel(fname):
            return os.path.relpath(os.path.join(latest_dir, fname), output_dir).replace("\\", "/")

        files_map = {}
        for ext, key in [("json", "json"), ("txt", "txt"), ("csv", "csv")]:
            fname = f"keywords_{latest_date}.{ext}"
            if os.path.exists(os.path.join(latest_dir, fname)):
                files_map[key] = _rel(fname)
        for ext, key in [("sector", "sector"), ("topics", "topics")]:
            fname = f"{ext}_{latest_date}.txt"
            if os.path.exists(os.path.join(latest_dir, fname)):
                files_map[key] = _rel(fname)

        # 扫描 news_raw 统计文章数、正文数和各来源数量
        total_articles = 0
        body_count = 0
        seen_urls = set()
        source_stats = {}
        for entry in os.listdir(output_dir):
            subdir = os.path.join(output_dir, entry)
            if not os.path.isdir(subdir) or entry.startswith("."):
                continue
            for fname in os.listdir(subdir):
                if fname.startswith("news_raw_") and fname.endswith(".json"):
                    try:
                        with open(os.path.join(subdir, fname), "r", encoding="utf-8") as f:
                            raw = json.load(f)
                        for art in raw.get("news", []):
                            url = art.get("url", "")
                            if url and url not in seen_urls:
                                seen_urls.add(url)
                                total_articles += 1
                                if art.get("body"):
                                    body_count += 1
                                src = art.get("source", "其他")
                                source_stats[src] = source_stats.get(src, 0) + 1
                    except Exception:
                        pass

        # 从保存的关键词数据重建 chain_data 和 keyword_expansion
        keywords_data = data.get("keywords", [])
        chain_data = categorize_keywords_by_chain(keywords_data[:50]) if keywords_data else {}
        keyword_expansion = expand_keyword_chain(keywords_data[:50]) if keywords_data else {}

        task_status.update({
            "running": False,
            "progress_list": [],
            "keywords": keywords_data,
            "by_sector": data.get("by_sector", {}),
            "data_keywords": data.get("data_keywords", []),
            "industry_keywords": data.get("industry_keywords", []),
            "suggestions": data.get("topic_suggestions", []),
            "files": files_map,
            "output_base": output_dir,
            "news_count": total_articles,
            "body_count": body_count,
            "total_articles": total_articles,
            "chain_data": chain_data,
            "keyword_expansion": keyword_expansion,
            "source_stats": source_stats,
            "error": None,
        })
        print(f"[startup] 已加载 {latest_date} 结果: {len(keywords_data)} 关键词, {total_articles} 篇文章, {body_count} 篇带正文, {len(source_stats)} 个来源")
    except Exception as e:
        print(f"[startup] 加载历史数据失败: {e}")


# ── 定时调度器（使用配置中的时间范围） ──

def _scheduler_loop():
    # 启动后等待一段时间再首次触发，避免立即覆盖从磁盘加载的数据
    time.sleep(180)
    while True:
        sc = _schedule_config
        if sc["enabled"] and (sc["start_hour"] <= datetime.now().hour < sc["end_hour"]):
            if not task_status["running"]:
                cfg = _saved_config
                print(f"[scheduler] 自动触发采集 ({datetime.now().hour}:00)")
                run_pipeline(cfg["output_dir"], cfg["top_k"], cfg["max_pages"],
                             cfg["collect_time_range"], cfg["max_body_articles"], "new")
        time.sleep(sc["interval_hours"] * 3600)


if __name__ == "__main__":
    print("=" * 50)
    print("  行业研究热点关键词工具（数据统计版）")
    print("=" * 50)
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 5000
    print(f"  启动地址: http://localhost:{port}")
    print("  定时采集: 自动（可在配置弹窗中调整时间）")
    print("  按 Ctrl+C 停止")
    print("=" * 50)
    load_latest_results()
    threading.Thread(target=_scheduler_loop, daemon=True).start()
    app.run(debug=False, host="0.0.0.0", port=port)
