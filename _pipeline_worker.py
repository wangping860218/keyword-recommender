"""
_pipeline_worker.py - pipeline 子进程
采集 + 正文提取 + 分析 + 保存，在独立进程中运行
"""
import sys, os, json, time
from collections import defaultdict
sys.stdout.reconfigure(encoding="utf-8")
sys.stderr.reconfigure(encoding="utf-8")

# 加载参数
param_path = sys.argv[1]
with open(param_path, "r", encoding="utf-8") as f:
    params = json.load(f)

output_dir = params["output_dir"]
top_k = params["top_k"]
max_pages = params["max_pages"]
collect_time_range = params["collect_time_range"]
max_body_articles = params.get("max_body_articles", 0)
mode = params.get("mode", "new")
status_file = params["status_file"]

# 切换到项目目录
os.chdir(os.path.dirname(os.path.abspath(__file__)))

from datetime import datetime

# 引用项目模块
from collector import collect_all_news, enrich_articles_with_bodies
from analyzer import (
    extract_keywords_with_sources, categorize_keywords,
    categorize_keywords_by_chain, expand_keyword_chain,
    generate_topic_suggestions,
    set_blacklist_output_dir,
    add_to_blacklist, remove_from_blacklist, load_blacklist,
)
from storage import (
    save_keywords, save_news_raw, get_latest_output_dir,
    save_keyword_history, filter_keywords_by_time,
)

# 缓存最终数据，log 时不清空
progress_list = []
_final_data: dict = {"body_progress": None, "body_count": 0, "total_articles": 0, "chain_data": {}}

def log(msg):
    progress_list.append(f"[{datetime.now().strftime('%H:%M:%S')}] {msg}")
    _write_status()

def _write_status(extra=None):
    data = {
        "progress_list": progress_list[-100:],
        "keywords": _final_data.get("keywords", []),
        "by_sector": _final_data.get("by_sector", {}),
        "data_keywords": _final_data.get("data_keywords", []),
        "industry_keywords": _final_data.get("industry_keywords", []),
        "suggestions": _final_data.get("suggestions", []),
        "files": _final_data.get("files", {}),
        "news_count": _final_data.get("news_count", 0),
        "body_count": _final_data.get("body_count", 0),
        "total_articles": _final_data.get("total_articles", 0),
        "body_progress": _final_data.get("body_progress"),
        "chain_data": _final_data.get("chain_data", {}),
        "keyword_expansion": _final_data.get("keyword_expansion", {}),
        "source_stats": _final_data.get("source_stats", {}),
        "cache_filtered": _final_data.get("cache_filtered", 0),
        "cache_total": _final_data.get("cache_total", 0),
        "error": _final_data.get("error", None),
    }
    if extra:
        data.update(extra)
        _final_data.update(extra)
    try:
        with open(status_file, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
    except Exception:
        pass

def progress_callback(source_name, status, page, total, count, total_global):
    if status == "start":
        log(f"开始采集 [{source_name}]...")
    elif status == "done":
        log(f"[{source_name}] 完成: {count} 条 (累计 {total_global} 条)")
        _write_status({"news_count": total_global})
    elif status == "error":
        log(f"[{source_name}] 采集异常, 已跳过")

def write_final(keywords, cats, suggestions, paths, output_base, news_count, body_count=0, total_articles=0):
    """写出最终结果（基于全部历史+新增文章的汇总数据）。"""
    data = {
        # 保存全部缓冲关键词，供前端黑名单过滤后仍能补齐到 top_k
        "keywords": keywords,
        "by_sector": {
            k: [kw["word"] for kw in v[:6]]
            for k, v in cats["by_sector"].items() if v
        },
        "data_keywords": [kw["word"] for kw in cats.get("data_keywords", [])[:8]],
        "industry_keywords": [kw["word"] for kw in cats.get("industry_keywords", [])[:8]],
        "suggestions": suggestions[:8],
        "files": {
            "json": os.path.relpath(paths["json"], output_base).replace("\\", "/"),
            "txt": os.path.relpath(paths["txt"], output_base).replace("\\", "/"),
            "csv": os.path.relpath(paths["csv"], output_base).replace("\\", "/"),
            "sector": os.path.relpath(paths["sector"], output_base).replace("\\", "/"),
            "topics": os.path.relpath(paths["topics"], output_base).replace("\\", "/"),
        },
        "chain_data": categorize_keywords_by_chain(keywords[:top_k]),
        "keyword_expansion": expand_keyword_chain(keywords[:top_k]),
        "news_count": news_count,
        "body_count": body_count,
        "total_articles": total_articles or news_count,
        "body_progress": None,
        "error": None,
    }
    _write_status(data)

try:
    log("开始大规模采集行业热点...")
    collect_result = collect_all_news(
        max_pages=max_pages,
        progress_callback=progress_callback,
    )
    news_list = collect_result["news"] if isinstance(collect_result, dict) else collect_result

    if not news_list:
        log("未采集到新闻")
        _write_status({"error": "未采集到新闻，请检查网络"})
        sys.exit(0)

    news_count = len(news_list)
    log(f"采集完成，共采集 {news_count} 条新闻")
    _write_status({"news_count": news_count, "cache_filtered": 0, "cache_total": 0})

    # 正文提取
    log("正在扫描标题热词并抓取相关文章正文...")
    news_count_total = len(news_list)
    body_count = 0
    _write_status({"total_articles": news_count_total})
    try:
        def _on_body_progress(current, total):
            log(f"正文提取中 ({current}/{total})...")
            _write_status({"body_progress": {"current": current, "total": total}})
        kw_max = max_body_articles if max_body_articles > 0 else None
        enrich_articles_with_bodies(news_list, max_articles=kw_max, progress_callback=_on_body_progress)
        body_count = sum(1 for a in news_list if a.get("body"))
        log(f"正文提取完成: {body_count} 篇带正文")
        _write_status({"body_count": body_count, "body_progress": None})
    except Exception as e:
        log(f"正文提取异常（跳过）: {e}")

    # 输出目录
    date_str = datetime.now().strftime("%Y-%m-%d")
    output_dir_final = get_latest_output_dir(output_dir)
    output_base = os.path.dirname(os.path.abspath(output_dir_final))
    set_blacklist_output_dir(output_base)

    # 合并全部历史新闻（含正文）用于关键词提取，确保基于所有已采集文章
    all_news = list(news_list)
    seen_urls = {a.get("url", "") for a in news_list if a.get("url")}
    loaded_count = 0
    if os.path.isdir(output_base):
        for entry in os.listdir(output_base):
            subdir = os.path.join(output_base, entry)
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
                                all_news.append(article)
                                loaded_count += 1
                    except Exception:
                        pass
    if loaded_count > 0:
        log(f"合并历史新闻: 新增 {loaded_count} 篇（累计 {len(all_news)} 篇用于关键词提取）")

    # 统计各来源文章数量
    source_stats = defaultdict(int)
    body_count_total = 0
    for a in all_news:
        src = a.get("source", "其他")
        source_stats[src] += 1
        if a.get("body"):
            body_count_total += 1
    _write_status({"source_stats": dict(source_stats), "total_articles": len(all_news), "body_count": body_count_total})

    # 关键词提取
    log(f"正在提取行业关键词（含来源追溯，基于全部 {len(all_news)} 篇文章）...")
    # 提取 top_k * 3 的关键词，用户拉黑后仍有缓冲可补齐到 top_k
    extract_k = max(top_k * 3, 300)
    keywords = extract_keywords_with_sources(all_news, top_k=extract_k)
    if not keywords:
        log("未提取到有效关键词")
        _write_status({"error": "关键词提取失败"})
        sys.exit(0)

    log(f"提取到 {len(keywords)} 个行业关键词（缓冲后）")

    # 近7日合并
    if collect_time_range == "week":
        history_dir = os.path.join(output_base, "history")
        if os.path.isdir(history_dir):
            historical = filter_keywords_by_time(history_dir, "week", 0)
            if historical:
                word_map = {kw["word"]: kw for kw in keywords}
                merged_count = 0
                for hkw in historical:
                    if hkw["word"] in word_map:
                        word_map[hkw["word"]]["score"] += hkw["score"] * 0.3
                    else:
                        hkw["score"] *= 0.5
                        word_map[hkw["word"]] = dict(hkw)
                        merged_count += 1
                keywords = sorted(word_map.values(), key=lambda x: x["score"], reverse=True)
                log(f"合并近7日历史关键词: 新增 {merged_count} 个，总计 {len(keywords)} 个")

    # 分类
    log("正在按行业赛道分类...")
    cats = categorize_keywords(keywords[:top_k])

    # 选题建议
    log("生成选题建议...")
    suggestions = generate_topic_suggestions(keywords)

    # 保存
    paths = save_keywords(keywords, output_dir_final, date_str)
    save_news_raw(news_list, output_dir_final, date_str)

    # 历史
    history_dir = os.path.join(output_base, "history")
    save_keyword_history(keywords, history_dir, date_str)

    write_final(keywords, cats, suggestions, paths, output_base, news_count, body_count_total, len(all_news))
    log("全部完成！")

except Exception as e:
    import traceback
    tb = traceback.format_exc()
    log(f"出错: {e}")
    _write_status({"error": str(e)})
    print(f"WORKER ERROR: {tb}", file=sys.stderr)
    sys.exit(1)
