"""
recommender.py - 智能关键词推荐模块
根据采集数据分析热度变化、情感波动，自动推荐高价值关键词
"""

import os
import json
import re
from datetime import datetime, timedelta
from collections import Counter, defaultdict
from typing import List, Dict, Optional, Tuple
import jieba
import jieba.analyse

# 行业核心词库
INDUSTRY_CORES = [
    "新能源汽车", "锂电池", "固态电池", "钠离子电池", "光伏", "风电", "储能",
    "半导体", "芯片", "人工智能", "大模型", "AIGC", "机器人", "人形机器人",
    "医疗器械", "创新药", "生物医药", "半导体设备", "智能驾驶", "自动驾驶",
    "数字经济", "工业软件", "云计算", "数据要素", "量子计算", "氢能",
    "低空经济", "商业航天", "卫星互联网", "碳中和", "虚拟电厂",
]

DATA_WORDS = [
    "市场规模", "出货量", "装机量", "渗透率", "增长率", "市场份额",
    "产量", "产值", "产能", "库存", "均价", "营收", "利润",
]

ESI_CHANGE_THRESHOLD = 15
MIN_MENTION_COUNT = 5

class KeywordRecommender:
    def __init__(self, data_dir: str = None):
        self.data_dir = data_dir or os.path.join(os.path.dirname(__file__), "recommender_data")
        os.makedirs(self.data_dir, exist_ok=True)
        self.history_file = os.path.join(self.data_dir, "keyword_history.json")
        self.pending_file = os.path.join(self.data_dir, "pending_recommendations.json")
        self.monitored_file = os.path.join(self.data_dir, "monitored_keywords.json")
        self._load_data()

    def _load_data(self):
        if os.path.exists(self.history_file):
            with open(self.history_file, "r", encoding="utf-8") as f:
                self.history = json.load(f)
        else:
            self.history = {}
        if os.path.exists(self.pending_file):
            with open(self.pending_file, "r", encoding="utf-8") as f:
                self.pending = json.load(f)
        else:
            self.pending = []
        if os.path.exists(self.monitored_file):
            with open(self.monitored_file, "r", encoding="utf-8") as f:
                self.monitored = json.load(f)
        else:
            self.monitored = []

    def _save_data(self):
        with open(self.history_file, "w", encoding="utf-8") as f:
            json.dump(self.history, f, ensure_ascii=False, indent=2)
        with open(self.pending_file, "w", encoding="utf-8") as f:
            json.dump(self.pending, f, ensure_ascii=False, indent=2)
        with open(self.monitored_file, "w", encoding="utf-8") as f:
            json.dump(self.monitored, f, ensure_ascii=False, indent=2)

    def analyze_articles(self, articles: List[Dict]) -> Dict:
        if not articles:
            return {"keywords": {}, "signals": [], "recommendations": [], "pending_count": 0, "monitored_count": 0}
        word_counter = Counter()
        keyword_sources = defaultdict(list)
        for article in articles:
            text = (article.get("title", "") + " " + article.get("body", ""))[:5000]
            words = jieba.analyse.extract_tags(text, topK=30, withWeight=True)
            for word, weight in words:
                if len(word) >= 2:
                    word_counter[word] += weight
                    keyword_sources[word].append({
                        "title": article.get("title", "")[:50],
                        "time": article.get("time", ""),
                        "source": article.get("source", ""),
                    })
        recommendations = []
        signals = []
        for word, count in word_counter.most_common(100):
            is_monitored = any(w["word"] == word for w in self.monitored)
            esi = self._calculate_esi(word, count, keyword_sources.get(word, []))
            old_esi = self.history.get(word, {}).get("esi", 50)
            esi_change = esi - old_esi
            recommend_reason = None
            if not is_monitored and count >= MIN_MENTION_COUNT:
                if any(core in word for core in INDUSTRY_CORES):
                    recommend_reason = "新行业热点"
                elif any(dw in word for dw in DATA_WORDS):
                    recommend_reason = "数据维度词"
                elif esi_change >= ESI_CHANGE_THRESHOLD:
                    recommend_reason = f"ESI上升{esi_change:.0f}分"
                elif esi >= 70:
                    recommend_reason = "高热度关键词"
            if abs(esi_change) >= 10:
                signals.append({"word": word, "esi": esi, "esi_change": esi_change, "mention_count": count, "type": "rise" if esi_change > 0 else "fall", "time": datetime.now().isoformat()})
            if recommend_reason and not is_monitored:
                recommendations.append({"word": word, "esi": esi, "esi_change": esi_change, "mention_count": count, "reason": recommend_reason, "sources": keyword_sources.get(word, [])[:3], "time": datetime.now().isoformat()})
            self.history[word] = {"esi": esi, "count": count, "last_update": datetime.now().isoformat()}
        recommendations.sort(key=lambda x: (x["esi"], x["mention_count"]), reverse=True)
        signals.sort(key=lambda x: abs(x["esi_change"]), reverse=True)
        self.pending = recommendations[:20]
        self._save_data()
        return {"keywords": dict(word_counter.most_common(50)), "signals": signals[:10], "recommendations": recommendations[:10], "pending_count": len(self.pending), "monitored_count": len(self.monitored)}

    def _calculate_esi(self, word: str, count: int, sources: List) -> float:
        base = 50
        if any(core in word for core in INDUSTRY_CORES):
            base += 15
        if any(dw in word for dw in DATA_WORDS):
            base += 10
        if count >= 20:
            base += 15
        elif count >= 10:
            base += 10
        elif count >= 5:
            base += 5
        if sources:
            base += min(len(sources) * 2, 10)
        return min(100, max(0, base))

    def get_pending(self) -> List[Dict]:
        return self.pending

    def approve_keyword(self, word: str) -> bool:
        rec = next((r for r in self.pending if r["word"] == word), None)
        if rec:
            self.monitored.append({"word": word, "esi": rec["esi"], "added_time": datetime.now().isoformat(), "reason": rec.get("reason", "")})
            self.pending = [r for r in self.pending if r["word"] != word]
            self._save_data()
            return True
        return False

    def reject_keyword(self, word: str) -> bool:
        self.pending = [r for r in self.pending if r["word"] != word]
        self._save_data()
        return True

    def get_monitored_keywords(self) -> List[Dict]:
        return self.monitored

    def remove_monitored(self, word: str) -> bool:
        self.monitored = [w for w in self.monitored if w["word"] != word]
        self._save_data()
        return True

_recommender = None

def get_recommender() -> KeywordRecommender:
    global _recommender
    if _recommender is None:
        _recommender = KeywordRecommender()
    return _recommender