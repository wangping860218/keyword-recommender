"""
_search_worker.py - 搜索子进程
独立进程中执行：关键词搜索 → 正文提取 → 保存结果
状态通过 status_file JSON 与主进程通信
"""
import sys, os, json, time
sys.stdout.reconfigure(encoding="utf-8")
sys.stderr.reconfigure(encoding="utf-8")

# 加载参数
param_path = sys.argv[1]
with open(param_path, "r", encoding="utf-8") as f:
    params = json.load(f)

keyword = params["keyword"]
max_results = params.get("max_results", 20)
time_range = params.get("time_range")
site_filter = params.get("site_filter")
search_requirement = params.get("search_requirement") or None
fetch_body = params.get("fetch_body", True)
output_dir = params["output_dir"]
status_file = params["status_file"]

# 切换到项目目录
os.chdir(os.path.dirname(os.path.abspath(__file__)))

from datetime import datetime
from searcher import search_articles, save_search_results


def _write_status(data):
    try:
        with open(status_file, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
    except Exception:
        pass


try:
    # ── 阶段1：搜索 ──
    _write_status({
        "running": True, "stage": "search",
        "progress": 0, "total": max_results,
        "log": f"正在搜索: {keyword}",
        "keyword": keyword, "results": [], "error": None, "body_count": 0,
    })

    results = search_articles(keyword, max_results=max_results,
                              time_range=time_range, site_filter=site_filter,
                              search_requirement=search_requirement)

    if not results:
        _write_status({
            "running": False, "stage": "done",
            "progress": 0, "total": 0,
            "log": "未搜索到结果",
            "keyword": keyword, "results": [], "error": "未搜索到结果",
            "body_count": 0,
        })
        sys.exit(0)

    _write_status({
        "running": True, "stage": "search_done",
        "progress": len(results), "total": len(results),
        "log": f"搜索完成，共 {len(results)} 条结果",
        "keyword": keyword, "results": results, "error": None, "body_count": 0,
    })

    # ── 阶段2：正文提取 ──
    body_count = 0
    if fetch_body:
        _write_status({
            "running": True, "stage": "fetching_body",
            "progress": 0, "total": len(results),
            "log": "正在提取文章正文...",
            "keyword": keyword, "results": results, "error": None, "body_count": 0,
        })

        try:
            from collector import enrich_articles_with_bodies

            news_list = []
            for r in results:
                news_list.append({
                    "url": r["url"],
                    "title": r["title"],
                    "source": r.get("source", ""),
                })

            def _on_body_progress(current, total):
                _write_status({
                    "running": True, "stage": "fetching_body",
                    "progress": current, "total": total,
                    "log": f"正文提取中 ({current}/{total})...",
                    "keyword": keyword, "results": results,
                    "error": None, "body_count": body_count,
                })

            enrich_articles_with_bodies(news_list, max_articles=len(news_list),
                                        progress_callback=_on_body_progress)

            # 合并正文到结果
            url_body_map = {a.get("url", ""): a.get("body", "") for a in news_list}
            for r in results:
                r["body"] = url_body_map.get(r["url"], "")
                if r["body"]:
                    body_count += 1
        except Exception as e:
            # 正文提取失败不致命，继续保存结果
            _write_status({
                "running": True, "stage": "body_skipped",
                "progress": len(results), "total": len(results),
                "log": f"正文提取跳过: {e}",
                "keyword": keyword, "results": results, "error": None, "body_count": 0,
            })

    # ── 保存结果 ──
    filepath = save_search_results(keyword, results, output_dir)

    _write_status({
        "running": False, "stage": "done",
        "progress": len(results), "total": len(results),
        "log": f"完成！共 {len(results)} 条结果，{body_count} 篇带正文",
        "keyword": keyword, "results": results, "error": None,
        "body_count": body_count, "filepath": filepath,
    })

except Exception as e:
    import traceback
    tb = traceback.format_exc()
    _write_status({
        "running": False, "stage": "error",
        "progress": 0, "total": 0,
        "log": f"出错: {e}",
        "keyword": keyword, "results": [], "error": str(e),
        "body_count": 0,
    })
    print(f"SEARCH WORKER ERROR: {tb}", file=sys.stderr)
    sys.exit(1)
