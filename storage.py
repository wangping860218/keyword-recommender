"""
storage.py - 结果存储模块
保存关键词、来源追溯、汇总表
"""

import json, csv, os
from datetime import datetime, date
from typing import Optional

from analyzer import categorize_keywords, generate_topic_suggestions, categorize_keywords_by_chain, expand_keyword_chain


def save_keywords(
    keywords: list[dict],
    output_dir: str,
    date_str: Optional[str] = None,
) -> dict[str, str]:
    """保存关键词结果，含来源追溯和汇总表"""
    if date_str is None:
        date_str = date.today().isoformat()

    os.makedirs(output_dir, exist_ok=True)
    cats = categorize_keywords(keywords)
    suggestions = generate_topic_suggestions(keywords)
    paths = {}

    # ── 1. JSON 完整数据（含来源文章） ──
    json_path = os.path.join(output_dir, f"keywords_{date_str}.json")
    json_data = {
        "date": date_str,
        "generated_at": datetime.now().isoformat(),
        "total_keywords": len(keywords),
        "keywords": keywords,
        "by_sector": {k: v for k, v in cats["by_sector"].items() if v},
        "data_keywords": cats.get("data_keywords", []),
        "industry_keywords": cats.get("industry_keywords", []),
        "topic_suggestions": suggestions,
        "chain_data": categorize_keywords_by_chain(keywords[:50]),
        "keyword_expansion": expand_keyword_chain(keywords[:50]),
    }
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(json_data, f, ensure_ascii=False, indent=2)
    paths["json"] = json_path

    # ── 2. TXT 排名+来源 ──
    txt_path = os.path.join(output_dir, f"keywords_{date_str}.txt")
    with open(txt_path, "w", encoding="utf-8") as f:
        f.write(f"行业研究热点关键词 ({date_str})\n")
        f.write("=" * 70 + "\n\n")

        f.write("【综合排名（按可数据统计性加权）】\n")
        f.write("-" * 60 + "\n")
        for i, kw in enumerate(keywords[:50], 1):
            f.write(f"{i:3d}. {kw['word']:12s}  得分:{kw['score']:.4f}  "
                    f"[{kw.get('sector','')}]  来自{kw.get('source_count',0)}篇文章\n")
            for src in kw.get("source_articles", [])[:3]:
                f.write(f"      → {src}\n")
            f.write("\n")
    paths["txt"] = txt_path

    # ── 3. CSV 汇总表（可导入Excel） ──
    csv_path = os.path.join(output_dir, f"keywords_{date_str}.csv")
    with open(csv_path, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow([
            "排名", "关键词", "热度得分", "出现次数",
            "行业赛道", "研究维度", "来源文章数", "来源文章"
        ])
        for i, kw in enumerate(keywords[:100], 1):
            sources = "; ".join(kw.get("source_articles", [])[:5])
            writer.writerow([
                i,
                kw["word"],
                kw["score"],
                kw.get("count", 0),
                kw.get("sector", ""),
                kw.get("dimension", ""),
                kw.get("source_count", 0),
                sources,
            ])
    paths["csv"] = csv_path

    # ── 4. 行业赛道分类 ──
    sector_path = os.path.join(output_dir, f"sector_{date_str}.txt")
    with open(sector_path, "w", encoding="utf-8") as f:
        f.write(f"行业赛道热点分布 ({date_str})\n")
        f.write("=" * 50 + "\n\n")
        for sector, words in cats["by_sector"].items():
            if not words:
                continue
            f.write(f"【{sector}】\n")
            for w in words[:8]:
                f.write(f"  • {w['word']} (热度:{w['score']:.3f})  来自{w.get('source_count',0)}篇文章\n")
            if len(words) > 8:
                f.write(f"  ... 共{len(words)}个\n")
            f.write("\n")
    paths["sector"] = sector_path

    # ── 5. 选题建议 ──
    topic_path = os.path.join(output_dir, f"topics_{date_str}.txt")
    with open(topic_path, "w", encoding="utf-8") as f:
        f.write(f"行业文章选题建议 ({date_str})\n")
        f.write("=" * 50 + "\n\n")
        for i, s in enumerate(suggestions, 1):
            f.write(f"{i:2d}. {s['title']}\n")
            f.write(f"    核心词: {s['keywords']}  推荐指数: {s['confidence']:.0%}\n\n")
    paths["topics"] = topic_path

    return paths


def save_news_raw(news_list: list[dict], output_dir: str, date_str: Optional[str] = None) -> str:
    if date_str is None:
        date_str = date.today().isoformat()
    os.makedirs(output_dir, exist_ok=True)
    path = os.path.join(output_dir, f"news_raw_{date_str}.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"date": date_str, "total": len(news_list), "news": news_list},
                  f, ensure_ascii=False, indent=2)
    return path


def get_latest_output_dir(base_dir: str) -> str:
    today = date.today().isoformat()
    output_dir = os.path.join(base_dir, today)
    os.makedirs(output_dir, exist_ok=True)
    return output_dir


# ── 关键词历史存储（供时间筛选功能使用） ──


def save_keyword_history(keywords: list[dict], history_dir: str, date_str: str) -> str:
    """将本次关键词快照保存到历史目录，用于后续时间筛选。"""
    os.makedirs(history_dir, exist_ok=True)
    history_data = {
        "date": date_str,
        "keywords": [{
            "word": kw["word"],
            "score": kw["score"],
            "sector": kw.get("sector", ""),
            "dimension": kw.get("dimension", ""),
            "source_count": kw.get("source_count", 0),
        } for kw in keywords],
    }
    path = os.path.join(history_dir, f"{date_str}.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(history_data, f, ensure_ascii=False, indent=2)
    return path


def load_keyword_history(history_dir: str, date_str: str) -> list[dict]:
    """加载指定日期的历史关键词。"""
    path = os.path.join(history_dir, f"{date_str}.json")
    if not os.path.exists(path):
        return []
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    return data.get("keywords", [])


def get_available_dates(history_dir: str) -> list[str]:
    """返回 history_dir 下所有有数据的日期（排序后）。"""
    if not os.path.isdir(history_dir):
        return []
    dates = []
    for fname in sorted(os.listdir(history_dir)):
        if fname.endswith(".json") and len(fname) == 15:  # YYYY-MM-DD.json
            dates.append(fname[:-5])
    return sorted(dates)


def filter_keywords_by_time(
    history_dir: str,
    time_range: str = "day",
    exclude_last_days: int = 0,
) -> list[dict]:
    """按时间范围筛选关键词，支持排除近期已出现词。"""
    from datetime import datetime, timedelta

    today = datetime.now()
    today_str = today.strftime("%Y-%m-%d")

    # 确定要加载的日期范围
    if time_range == "day":
        days = 0
    elif time_range == "week":
        days = 7
    elif time_range == "month":
        days = 30
    else:
        return []

    start_date = (today - timedelta(days=days)).strftime("%Y-%m-%d")
    all_dates = get_available_dates(history_dir)
    dates_to_load = [d for d in all_dates if start_date <= d <= today_str]

    if not dates_to_load:
        return []

    # 先计算排除集（如果设置了 exclude_last_days）
    excluded_words: set[str] = set()
    if exclude_last_days > 0:
        exclude_start = (today - timedelta(days=exclude_last_days)).strftime("%Y-%m-%d")
        for d in all_dates:
            if exclude_start <= d < today_str:
                hist = load_keyword_history(history_dir, d)
                for kw in hist:
                    excluded_words.add(kw["word"])

    # 加载目标日期范围内的关键词，跨天聚合
    word_data: dict[str, dict] = {}
    for d in dates_to_load:
        hist = load_keyword_history(history_dir, d)
        for kw in hist:
            w = kw["word"]
            if w in excluded_words:
                continue
            if w not in word_data:
                word_data[w] = {
                    "word": w,
                    "score": 0,
                    "sector": kw.get("sector", ""),
                    "dimension": kw.get("dimension", ""),
                    "source_count": kw.get("source_count", 0),
                }
            word_data[w]["score"] += kw.get("score", 0)

    result = sorted(word_data.values(), key=lambda x: x["score"], reverse=True)
    return result
